import csv

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User

from .forms import (
    DailyProgressSubmissionForm,
    ProgressLinkReviewForm,
    ProjectDocumentForm,
    ProjectForm,
    ScheduleActivityForm,
    validate_uploaded_document,
)
from .linking import link_progress_to_activity
from .models import (
    ActivityHistory,
    ActivityMatch,
    ActivityNotification,
    DailyProgressLog,
    NotificationReadReceipt,
    ProgressReview,
    Project,
    ProjectDocument,
    ScheduleActivity,
)
from .services import (
    build_analytics_context,
    build_main_dashboard_context,
    build_notifications_context,
    build_project_listing_context,
    build_supervisor_dashboard_context,
    can_create_project,
    can_delete_document,
    can_delete_project,
    can_edit_project,
    open_protected_media_file,
    emit_approaching_deadline_alerts,
    get_accessible_activities,
    get_accessible_notifications,
    get_unread_notification_count,
    record_activity_history,
    sync_project_assignments,
)


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def project_list_view(request):
    """Protected Project Listing with search, filters, pagination, and RBAC actions."""
    context = build_project_listing_context(request.user, request.GET, per_page=8)
    return render(request, 'projects/project_list.html', context)


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def project_create_view(request):
    """Create a new infrastructure project in the database."""
    if not can_create_project(request.user):
        raise PermissionDenied('You do not have permission to create projects.')

    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        form = ProjectForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            project = form.save(commit=False)
            project.created_by = request.user
            if not project.manager and request.user.is_project_manager_role:
                project.manager = request.user
            project.save()
            form.save_m2m()
            newly_assigned = sync_project_assignments(project, acting_user=request.user)

            record_activity_history(
                request.user,
                project,
                'Project',
                project.pk,
                ActivityHistory.Action.CREATE,
                f"Created project '{project.name}' ({project.code}).",
            )
            ActivityNotification.objects.create(
                project=project,
                actor=request.user,
                category=ActivityNotification.Category.PROJECT,
                title=f"Project '{project.name}' created",
                message=f'Created project {project.code} ({project.start_date} to {project.end_date}).',
            )
            for assigned_user, role_label in newly_assigned:
                record_activity_history(
                    request.user,
                    project,
                    'ProjectAssignment',
                    project.pk,
                    ActivityHistory.Action.ASSIGN,
                    f"Assigned {assigned_user.display_name} as {role_label} on {project.code}.",
                )
                if assigned_user and assigned_user.pk != request.user.pk:
                    ActivityNotification.objects.create(
                        project=project,
                        actor=request.user,
                        recipient=assigned_user,
                        category=ActivityNotification.Category.PROJECT,
                        title=f"Assigned to project '{project.name}' as {role_label}",
                        message=f'You have been assigned to {project.code} - {project.name}.',
                    )
            emit_approaching_deadline_alerts(Project.objects.filter(pk=project.pk))
            messages.success(request, f"Project '{project.name}' created successfully.")
            return redirect('projects:project_detail', pk=project.pk)
        messages.error(request, 'Please fix the highlighted errors before saving the project.')
    else:
        form = ProjectForm(user=request.user)

    return render(
        request,
        'projects/project_form.html',
        {
            'page_title': 'Create Project',
            'active_nav': 'projects',
            'form': form,
            'is_edit': False,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def project_edit_view(request, pk):
    """Edit an existing authorized infrastructure project."""
    accessible = Project.objects.for_user(request.user)
    project = get_object_or_404(accessible, pk=pk)
    if not can_edit_project(request.user, project):
        messages.error(request, 'You do not have permission to edit this project.')
        return redirect('projects:project_list')

    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        form = ProjectForm(request.POST, request.FILES, instance=project, user=request.user)
        if form.is_valid():
            updated = form.save()
            newly_assigned = sync_project_assignments(updated, acting_user=request.user)
            record_activity_history(
                request.user,
                updated,
                'Project',
                updated.pk,
                ActivityHistory.Action.UPDATE,
                f"Updated project '{updated.name}' ({updated.get_status_display()}).",
            )
            ActivityNotification.objects.create(
                project=updated,
                actor=request.user,
                category=ActivityNotification.Category.PROJECT,
                title=f"Project '{updated.name}' updated",
                message=f'Updated project details and status ({updated.get_status_display()}).',
            )
            for assigned_user, role_label in newly_assigned:
                record_activity_history(
                    request.user,
                    updated,
                    'ProjectAssignment',
                    updated.pk,
                    ActivityHistory.Action.ASSIGN,
                    f"Assigned {assigned_user.display_name} as {role_label} on {updated.code}.",
                )
                if assigned_user and assigned_user.pk != request.user.pk:
                    ActivityNotification.objects.create(
                        project=updated,
                        actor=request.user,
                        recipient=assigned_user,
                        category=ActivityNotification.Category.PROJECT,
                        title=f"Assigned to project '{updated.name}' as {role_label}",
                        message=f'You have been assigned to {updated.code} - {updated.name}.',
                    )
            emit_approaching_deadline_alerts(Project.objects.filter(pk=updated.pk))
            messages.success(request, f"Project '{updated.name}' updated successfully.")
            return redirect('projects:project_list')
        messages.error(request, 'Please fix the highlighted errors before updating the project.')
    else:
        form = ProjectForm(instance=project, user=request.user)

    return render(
        request,
        'projects/project_form.html',
        {
            'page_title': f'Edit {project.name}',
            'active_nav': 'projects',
            'form': form,
            'project': project,
            'is_edit': True,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def project_delete_view(request, pk):
    """Safely delete an authorized project after explicit POST confirmation."""
    accessible = Project.objects.for_user(request.user)
    project = get_object_or_404(accessible, pk=pk)
    if not can_delete_project(request.user, project):
        messages.error(request, 'You do not have permission to delete this project.')
        return redirect('projects:project_list')

    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        project_pk = project.pk
        project_name = project.name
        project_code = project.code
        project.delete()
        record_activity_history(
            request.user,
            None,
            'Project',
            project_pk,
            ActivityHistory.Action.DELETE,
            f"Deleted project '{project_name}' ({project_code}).",
        )
        ActivityNotification.objects.create(
            actor=request.user,
            category=ActivityNotification.Category.PROJECT,
            title=f"Project '{project_name}' ({project_code}) deleted",
            message='Project and linked schedule items were permanently removed.',
        )
        messages.success(request, f"Project '{project_name}' has been deleted.")
        return redirect('projects:project_list')

    return render(
        request,
        'projects/project_confirm_delete.html',
        {
            'page_title': f'Delete {project.name}',
            'active_nav': 'projects',
            'project': project,
            'unread_notification_count': unread_count,
        },
    )


@login_required
def project_detail_view(request, pk):
    """Protected Project Detail & Schedule overview scoped to permitted projects."""
    accessible = Project.objects.for_user(request.user).prefetch_related(
        'activities__progress_logs',
        'progress_logs__submitted_by',
        'progress_logs__activity',
        'supervisors',
    )
    project = get_object_or_404(accessible, pk=pk)
    as_of_date = timezone.localdate()
    planned = project.calculate_planned_progress(as_of_date=as_of_date)
    actual = project.calculate_actual_progress()
    can_edit = can_edit_project(request.user, project)

    active_tab = (request.GET.get('tab') or 'schedule').strip().lower()
    if active_tab not in ('overview', 'schedule', 'progress'):
        active_tab = 'schedule'

    visible_activities = list(
        get_accessible_activities(request.user, project=project).prefetch_related('progress_logs')
    )
    activity_rows = []
    for act in visible_activities:
        act_actual = round(act.actual_percent_in_range(), 1)
        act_planned = round(act.planned_percent_at(as_of_date), 1)
        act_status = act.get_activity_status(as_of_date=as_of_date)
        activity_rows.append(
            {
                'activity': act,
                'planned_percent': act_planned,
                'actual_percent': act_actual,
                'variance': round(act_actual - act_planned, 1),
                'status_label': act_status,
            }
        )

    logs_qs = project.progress_logs.select_related(
        'submitted_by', 'activity', 'suggested_activity', 'reviewed_by'
    ).prefetch_related('documents', 'activity_matches__suggested_activity')
    if request.user.is_site_supervisor_role:
        logs_qs = logs_qs.filter(Q(activity__in=visible_activities) | Q(submitted_by=request.user))
    all_logs = list(logs_qs)
    review_queue = [log for log in all_logs if log.needs_review]
    project_documents = [
        {
            'doc': doc,
            'can_delete': can_delete_document(request.user, doc),
        }
        for doc in project.documents.select_related('activity', 'progress_log', 'uploaded_by')[:20]
    ]

    unread_count = get_unread_notification_count(request.user, accessible)

    return render(
        request,
        'projects/project_detail.html',
        {
            'page_title': project.name,
            'active_nav': 'projects',
            'active_tab': active_tab,
            'project': project,
            'active_supervisors': list(project.get_active_supervisors()),
            'planned_progress': planned,
            'actual_progress': actual,
            'health_label': project.schedule_health_label(
                as_of_date=as_of_date,
                planned_override=planned,
                actual_override=actual,
            ),
            'can_edit': can_edit,
            'can_delete': can_delete_project(request.user, project),
            'activity_rows': activity_rows,
            'recent_logs': all_logs[:25],
            'review_queue': review_queue,
            'project_documents': project_documents,
            'project_activities': visible_activities,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def activity_create_view(request, pk):
    """Add a planned ScheduleActivity to an authorized project."""
    accessible = Project.objects.for_user(request.user)
    project = get_object_or_404(accessible, pk=pk)
    if not can_edit_project(request.user, project):
        messages.error(request, 'You do not have permission to add schedule activities to this project.')
        return redirect('projects:project_detail', pk=project.pk)

    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        form = ScheduleActivityForm(request.POST, project=project)
        if form.is_valid():
            activity = form.save(commit=False)
            activity.project = project
            activity.save()
            record_activity_history(
                request.user,
                project,
                'ScheduleActivity',
                activity.pk,
                ActivityHistory.Action.CREATE,
                f"Added schedule activity '{activity.name}' ({activity.activity_id}).",
            )
            ActivityNotification.objects.create(
                project=project,
                activity=activity,
                actor=request.user,
                recipient=activity.assigned_supervisor,
                category=ActivityNotification.Category.SCHEDULE,
                title=f"Schedule activity '{activity.name}' added",
                message=f'Added {activity.activity_id} ({activity.planned_start} to {activity.planned_end}).',
            )
            messages.success(request, f"Activity '{activity.name}' ({activity.activity_id}) added to schedule.")
            return redirect('projects:project_detail', pk=project.pk)
        messages.error(request, 'Please fix the highlighted errors below.')
    else:
        form = ScheduleActivityForm(
            project=project,
            initial={'planned_start': project.start_date, 'planned_end': project.end_date},
        )

    return render(
        request,
        'projects/activity_form.html',
        {
            'page_title': f'Add Activity | {project.name}',
            'active_nav': 'projects',
            'project': project,
            'form': form,
            'is_edit': False,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def activity_edit_view(request, pk, act_pk):
    """Edit an existing planned ScheduleActivity on an authorized project."""
    accessible = Project.objects.for_user(request.user)
    project = get_object_or_404(accessible, pk=pk)
    if not can_edit_project(request.user, project):
        messages.error(request, 'You do not have permission to edit schedule activities on this project.')
        return redirect('projects:project_detail', pk=project.pk)

    activity = get_object_or_404(ScheduleActivity, pk=act_pk, project=project)
    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        form = ScheduleActivityForm(request.POST, instance=activity, project=project)
        if form.is_valid():
            updated = form.save()
            record_activity_history(
                request.user,
                project,
                'ScheduleActivity',
                updated.pk,
                ActivityHistory.Action.UPDATE,
                f"Updated schedule activity '{updated.name}' ({updated.activity_id}).",
            )
            ActivityNotification.objects.create(
                project=project,
                activity=updated,
                actor=request.user,
                recipient=updated.assigned_supervisor,
                category=ActivityNotification.Category.SCHEDULE,
                title=f"Schedule activity '{updated.name}' updated",
                message=f'Updated {updated.activity_id} schedule details.',
            )
            messages.success(request, f"Activity '{updated.name}' updated.")
            return redirect('projects:project_detail', pk=project.pk)
        messages.error(request, 'Please fix the highlighted errors below.')
    else:
        form = ScheduleActivityForm(instance=activity, project=project)

    return render(
        request,
        'projects/activity_form.html',
        {
            'page_title': f'Edit Activity | {project.name}',
            'active_nav': 'projects',
            'project': project,
            'activity': activity,
            'form': form,
            'is_edit': True,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def activity_delete_view(request, pk, act_pk):
    """Safely delete a planned ScheduleActivity after POST confirmation."""
    accessible = Project.objects.for_user(request.user)
    project = get_object_or_404(accessible, pk=pk)
    if not can_edit_project(request.user, project):
        messages.error(request, 'You do not have permission to delete schedule activities on this project.')
        return redirect('projects:project_detail', pk=project.pk)

    activity = get_object_or_404(ScheduleActivity, pk=act_pk, project=project)
    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        act_pk_val = activity.pk
        act_name = activity.name
        act_id = activity.activity_id
        activity.delete()
        record_activity_history(
            request.user,
            project,
            'ScheduleActivity',
            act_pk_val,
            ActivityHistory.Action.DELETE,
            f"Deleted schedule activity '{act_name}' ({act_id}).",
        )
        ActivityNotification.objects.create(
            project=project,
            actor=request.user,
            category=ActivityNotification.Category.SCHEDULE,
            title=f"Schedule activity '{act_name}' ({act_id}) deleted",
            message='Activity removed from project construction schedule.',
        )
        messages.success(request, f"Activity '{act_name}' removed from schedule.")
        return redirect('projects:project_detail', pk=project.pk)

    return render(
        request,
        'projects/activity_confirm_delete.html',
        {
            'page_title': f'Delete {activity.name}',
            'active_nav': 'projects',
            'project': project,
            'activity': activity,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
@require_POST
def progress_link_review_view(request, pk, log_pk):
    """Allow an authorized manager/admin to confirm or reassign an uncertain activity link."""
    accessible = Project.objects.for_user(request.user)
    project = get_object_or_404(accessible, pk=pk)
    if not can_edit_project(request.user, project):
        messages.error(request, 'You do not have permission to review schedule links for this project.')
        return redirect('projects:project_detail', pk=project.pk)

    log_entry = get_object_or_404(DailyProgressLog, pk=log_pk, project=project)
    form = ProgressLinkReviewForm(request.POST, project=project)
    if form.is_valid():
        chosen_activity = form.cleaned_data['activity']
        prev_status = log_entry.status
        remarks = (request.POST.get('remarks') or '').strip()
        log_entry.activity = chosen_activity
        log_entry.needs_review = False
        log_entry.match_method = DailyProgressLog.MatchMethod.REVIEWED
        log_entry.match_confidence = 1.0
        log_entry.reviewed_by = request.user
        log_entry.reviewed_at = timezone.now()
        if remarks:
            log_entry.reviewer_remarks = remarks
        log_entry.save(
            update_fields=[
                'activity',
                'needs_review',
                'match_method',
                'match_confidence',
                'reviewed_by',
                'reviewed_at',
                'reviewer_remarks',
            ]
        )
        ActivityMatch.objects.filter(progress_log=log_entry).update(is_selected=False)
        ActivityMatch.objects.update_or_create(
            progress_log=log_entry,
            suggested_activity=chosen_activity,
            defaults={
                'confidence_score': 1.0,
                'match_method': DailyProgressLog.MatchMethod.REVIEWED,
                'rank': 1,
                'is_selected': True,
                'reason': remarks or f'Confirmed by {request.user.display_name}.',
            },
        )
        ProgressReview.objects.create(
            progress_log=log_entry,
            reviewer=request.user,
            previous_status=prev_status,
            new_status=log_entry.status,
            assigned_activity=chosen_activity,
            remarks=remarks or 'Confirmed schedule activity link.',
        )
        record_activity_history(
            request.user,
            project,
            'DailyProgressLog',
            log_entry.pk,
            ActivityHistory.Action.REVIEW,
            f"Confirmed schedule link to '{chosen_activity.activity_id}' for {log_entry.report_date} progress log.",
        )
        ActivityNotification.objects.create(
            project=project,
            activity=chosen_activity,
            progress_log=log_entry,
            actor=request.user,
            recipient=log_entry.submitted_by,
            category=ActivityNotification.Category.PROGRESS,
            title=f"Schedule link confirmed for '{chosen_activity.name}'",
            message=f'Progress entry from {log_entry.report_date} linked to {chosen_activity.activity_id}.',
        )
        messages.success(
            request,
            f"Linked progress record to '{chosen_activity.name}' ({chosen_activity.activity_id}).",
        )
    else:
        messages.error(request, 'Please select a valid schedule activity to confirm the link.')

    return redirect(f"{reverse('projects:project_detail', kwargs={'pk': project.pk})}?tab=progress")


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
@require_POST
def progress_log_status_view(request, pk, log_pk):
    """Approve or reject a daily progress submission so only verified logs count as actuals."""
    accessible = Project.objects.for_user(request.user)
    project = get_object_or_404(accessible, pk=pk)
    if not can_edit_project(request.user, project):
        messages.error(request, 'You do not have permission to approve progress for this project.')
        return redirect('projects:analytics')

    log_entry = get_object_or_404(DailyProgressLog, pk=log_pk, project=project)
    decision = (request.POST.get('decision') or '').strip().lower()
    remarks = (request.POST.get('remarks') or '').strip()
    if decision == DailyProgressLog.Status.APPROVED:
        if log_entry.status == DailyProgressLog.Status.APPROVED:
            messages.info(request, 'This progress submission has already been approved.')
        elif log_entry.needs_review or log_entry.activity is None:
            messages.error(
                request,
                'Cannot approve an unlinked or uncertain schedule match. Please confirm its activity link first.',
            )
        else:
            prev_status = log_entry.status
            log_entry.status = DailyProgressLog.Status.APPROVED
            log_entry.reviewed_by = request.user
            log_entry.reviewed_at = timezone.now()
            if remarks:
                log_entry.reviewer_remarks = remarks
            log_entry.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'reviewer_remarks'])
            ProgressReview.objects.create(
                progress_log=log_entry,
                reviewer=request.user,
                previous_status=prev_status,
                new_status=log_entry.status,
                assigned_activity=log_entry.activity,
                remarks=remarks or 'Approved daily progress submission.',
            )
            record_activity_history(
                request.user,
                project,
                'DailyProgressLog',
                log_entry.pk,
                ActivityHistory.Action.APPROVE,
                f"Approved {log_entry.quantity_completed} {log_entry.unit} on {log_entry.activity.activity_id} ({log_entry.report_date}).",
            )
            ActivityNotification.objects.create(
                project=project,
                activity=log_entry.activity,
                progress_log=log_entry,
                actor=request.user,
                recipient=log_entry.submitted_by,
                category=ActivityNotification.Category.PROGRESS,
                title=f"Progress approved for '{project.name}'",
                message=f'Approved field log from {log_entry.report_date}.',
            )
            messages.success(request, 'Daily progress submission approved and included in actual progress.')
    elif decision == DailyProgressLog.Status.REJECTED:
        if log_entry.status == DailyProgressLog.Status.REJECTED:
            messages.info(request, 'This progress submission has already been rejected.')
        else:
            prev_status = log_entry.status
            log_entry.status = DailyProgressLog.Status.REJECTED
            log_entry.needs_review = False
            log_entry.reviewed_by = request.user
            log_entry.reviewed_at = timezone.now()
            if remarks:
                log_entry.reviewer_remarks = remarks
            log_entry.save(
                update_fields=['status', 'needs_review', 'reviewed_by', 'reviewed_at', 'reviewer_remarks']
            )
            ProgressReview.objects.create(
                progress_log=log_entry,
                reviewer=request.user,
                previous_status=prev_status,
                new_status=log_entry.status,
                assigned_activity=log_entry.activity,
                remarks=remarks or 'Rejected daily progress submission.',
            )
            record_activity_history(
                request.user,
                project,
                'DailyProgressLog',
                log_entry.pk,
                ActivityHistory.Action.REJECT,
                f"Rejected daily progress log for '{project.name}' ({log_entry.report_date}).",
            )
            ActivityNotification.objects.create(
                project=project,
                activity=log_entry.activity,
                progress_log=log_entry,
                actor=request.user,
                recipient=log_entry.submitted_by,
                category=ActivityNotification.Category.ALERT,
                title=f"Progress submission rejected for '{project.name}'",
                message=f'Field log from {log_entry.report_date} was rejected by {request.user.display_name}.',
            )
            messages.info(request, 'Daily progress submission marked as rejected.')

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('projects:analytics')


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def analytics_view(request):
    """Protected Progress Analytics & Reports view comparing planned vs actual execution."""
    context = build_analytics_context(request.user, request.GET)
    return render(request, 'projects/analytics.html', context)


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def analytics_export_csv_view(request):
    """Export database-computed project and activity progress analytics as a CSV report."""
    context = build_analytics_context(request.user, request.GET)

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="infratrack_progress_report.csv"'

    writer = csv.writer(response)
    writer.writerow(['InfraTrack Progress Analytics Report'])
    writer.writerow(
        [
            'Overall Planned (%)',
            context['overall_planned_progress'],
            'Overall Approved Actual (%)',
            context['overall_actual_progress'],
            'Variance (%)',
            context['overall_variance'],
        ]
    )
    writer.writerow([])
    writer.writerow(['PROJECT SUMMARY'])
    writer.writerow(
        [
            'Project Code',
            'Project Name',
            'Status',
            'Total Weight',
            'Planned (%)',
            'Approved Actual (%)',
            'Variance (%)',
            'Delayed Activities',
        ]
    )
    for row in context['project_rows']:
        writer.writerow(
            [
                row['project'].code,
                row['project'].name,
                row['health_label'],
                row['total_weight'],
                row['planned_progress'],
                row['actual_progress'],
                row['variance'],
                row['delayed_activity_count'],
            ]
        )

    writer.writerow([])
    writer.writerow(['ACTIVITY-WISE PROGRESS'])
    writer.writerow(
        [
            'Project Code',
            'Activity ID',
            'Activity Name',
            'Planned Start',
            'Planned End',
            'Weight',
            'Planned (%)',
            'Approved Actual (%)',
            'Variance (%)',
            'Status',
        ]
    )
    for item in context['activity_rows']:
        act = item['activity']
        writer.writerow(
            [
                item['project'].code,
                act.activity_id or act.wbs_code,
                act.name,
                act.planned_start.isoformat(),
                act.planned_end.isoformat(),
                item['weight'],
                item['planned_percent'],
                item['actual_percent'],
                item['variance'],
                item['status_label'],
            ]
        )

    ActivityNotification.objects.create(
        actor=request.user,
        category=ActivityNotification.Category.REPORT,
        title='Progress Analytics CSV report exported',
        message=f"Exported report covering {context['total_projects']} project(s) and {context['total_activity_count']} activity(s).",
    )
    return response


@login_required
def submit_progress_view(request):
    """Submit daily execution progress for an authorized project & schedule activity."""
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    initial = {'report_date': timezone.localdate()}
    proj_param = (request.GET.get('project') or '').strip()
    act_param = (request.GET.get('activity') or '').strip()
    if proj_param.isdigit() and accessible.filter(pk=int(proj_param)).exists():
        initial['project'] = int(proj_param)
    if act_param.isdigit():
        act_obj = get_accessible_activities(request.user).filter(pk=int(act_param)).first()
        if act_obj:
            initial['activity'] = act_obj.pk
            initial['project'] = act_obj.project_id
            initial['unit'] = act_obj.unit

    if request.method == 'POST':
        form = DailyProgressSubmissionForm(request.POST, user=request.user)
        supporting_files = request.FILES.getlist('supporting_files')
        for f in supporting_files:
            try:
                validate_uploaded_document(f)
            except ValidationError as exc:
                form.add_error(None, f'{f.name}: {exc.message}')

        if form.is_valid():
            log = form.save(commit=False)
            log.submitted_by = request.user
            log.status = DailyProgressLog.Status.SUBMITTED
            if not log.notes and log.work_description:
                log.notes = log.work_description

            match_candidates = ()
            if log.activity is not None:
                log.suggested_activity = log.activity
                log.match_method = DailyProgressLog.MatchMethod.MANUAL
                log.match_confidence = 1.0
                log.needs_review = False
            else:
                match = link_progress_to_activity(
                    log.project,
                    activity_ref=log.raw_activity_text,
                    raw_text=f'{log.work_description} {log.delay_remarks}'.strip(),
                )
                log.activity = match.activity
                log.suggested_activity = match.activity
                log.match_method = match.method
                log.match_confidence = match.confidence
                log.needs_review = match.needs_review
                match_candidates = match.candidates

            if not log.unit and log.activity is not None:
                log.unit = log.activity.unit

            log.save()

            if log.match_method == DailyProgressLog.MatchMethod.MANUAL and log.activity is not None:
                ActivityMatch.objects.create(
                    progress_log=log,
                    suggested_activity=log.activity,
                    confidence_score=1.0,
                    match_method=DailyProgressLog.MatchMethod.MANUAL,
                    rank=1,
                    is_selected=True,
                    reason='Manually selected by submitter.',
                )
            else:
                for rank_idx, cand in enumerate(match_candidates, start=1):
                    ActivityMatch.objects.create(
                        progress_log=log,
                        suggested_activity=cand.activity,
                        confidence_score=cand.confidence,
                        match_method=cand.method,
                        rank=rank_idx,
                        is_selected=(not log.needs_review and rank_idx == 1),
                        reason=cand.reason[:255],
                    )

            record_activity_history(
                request.user,
                log.project,
                'DailyProgressLog',
                log.pk,
                ActivityHistory.Action.SUBMIT,
                f"Submitted {log.quantity_completed} {log.unit} for '{log.project.name}' ({log.get_match_method_display()}).",
                metadata={'match_confidence': log.match_confidence, 'needs_review': log.needs_review},
            )

            for uploaded_file in supporting_files:
                is_image = (uploaded_file.content_type or '').startswith('image/')
                ProjectDocument.objects.create(
                    project=log.project,
                    activity=log.activity,
                    progress_log=log,
                    uploaded_by=request.user,
                    title=uploaded_file.name,
                    document_type=(
                        ProjectDocument.DocumentType.PHOTO
                        if is_image
                        else ProjectDocument.DocumentType.INSPECTION
                    ),
                    file=uploaded_file,
                    notes=f'Attached to daily progress report ({log.report_date}).',
                )

            if log.needs_review:
                notif_title = f"Progress submitted for '{log.project.name}' (Needs Schedule Review)"
                notif_msg = (
                    f"Suggested link: {log.activity.name} ({int(log.match_confidence * 100)}% confidence). "
                    'Manager review required before approval.'
                    if log.activity
                    else 'No confident schedule match found. Manager assignment required.'
                )
                notif_cat = ActivityNotification.Category.ALERT
            else:
                notif_title = f"Daily progress submitted for '{log.project.name}'"
                notif_msg = (
                    f"Linked to {log.activity.activity_id} ({log.get_match_method_display()})."
                    if log.activity
                    else 'Submitted for verification.'
                )
                notif_cat = ActivityNotification.Category.PROGRESS

            ActivityNotification.objects.create(
                project=log.project,
                activity=log.activity,
                progress_log=log,
                actor=request.user,
                category=notif_cat,
                title=notif_title,
                message=notif_msg,
            )

            if log.needs_review:
                messages.success(
                    request,
                    'Daily progress submitted! Match confidence was uncertain, so it has been queued for manager review.',
                )
            else:
                messages.success(
                    request,
                    'Daily progress submitted successfully for manager approval.',
                )

            dest = (
                'dashboard:supervisor_dashboard'
                if request.user.is_site_supervisor_role
                else 'projects:project_detail'
            )
            if dest == 'projects:project_detail':
                return redirect(f"{reverse(dest, kwargs={'pk': log.project.pk})}?tab=progress")
            return redirect(dest)
        messages.error(request, 'Please fix the highlighted errors before submitting progress.')
    else:
        form = DailyProgressSubmissionForm(user=request.user, initial=initial)

    activities_qs = get_accessible_activities(request.user)
    activity_catalog = [
        {
            'id': act.pk,
            'project_id': act.project_id,
            'activity_id': act.activity_id or act.wbs_code,
            'name': act.name,
            'planned_quantity': float(act.planned_quantity) if act.planned_quantity is not None else 100.0,
            'unit': act.unit or '%',
        }
        for act in activities_qs
    ]

    return render(
        request,
        'projects/submit_progress.html',
        {
            'page_title': 'Submit Daily Progress',
            'active_nav': 'submit_progress',
            'form': form,
            'activity_catalog': activity_catalog,
            'unread_notification_count': unread_count,
        },
    )


@login_required
def upload_documents_view(request):
    """Upload, list, and link supporting site documents/images for authorized projects."""
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    initial = {}
    proj_param = (request.GET.get('project') or '').strip()
    act_param = (request.GET.get('activity') or '').strip()
    log_param = (request.GET.get('progress_log') or '').strip()
    if proj_param.isdigit() and accessible.filter(pk=int(proj_param)).exists():
        initial['project'] = int(proj_param)
    if act_param.isdigit():
        act_obj = get_accessible_activities(request.user).filter(pk=int(act_param)).first()
        if act_obj:
            initial['activity'] = act_obj.pk
            initial['project'] = act_obj.project_id
    if log_param.isdigit():
        log_obj = DailyProgressLog.objects.filter(pk=int(log_param), project__in=accessible).first()
        if log_obj:
            initial['progress_log'] = log_obj.pk
            initial['project'] = log_obj.project_id
            if log_obj.activity_id:
                initial['activity'] = log_obj.activity_id

    if request.method == 'POST':
        form = ProjectDocumentForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            doc = form.save(commit=False)
            doc.uploaded_by = request.user
            doc.save()
            record_activity_history(
                request.user,
                doc.project,
                'ProjectDocument',
                doc.pk,
                ActivityHistory.Action.UPLOAD,
                f"Uploaded document '{doc.title}' ({doc.filename}).",
            )
            ActivityNotification.objects.create(
                project=doc.project,
                activity=doc.activity,
                progress_log=doc.progress_log,
                actor=request.user,
                category=ActivityNotification.Category.PROJECT,
                title=f"Document '{doc.title}' uploaded",
                message=f'Uploaded {doc.get_document_type_display()} ({doc.filename}) for {doc.project.name}.',
            )
            messages.success(request, f"Document '{doc.title}' uploaded successfully.")
            return redirect('projects:upload_documents')
        messages.error(request, 'Please fix the highlighted errors before uploading.')
    else:
        form = ProjectDocumentForm(user=request.user, initial=initial)

    documents_qs = ProjectDocument.objects.filter(project__in=accessible).select_related(
        'project', 'activity', 'progress_log', 'uploaded_by'
    )[:40]
    doc_rows = [
        {'doc': doc, 'can_delete': can_delete_document(request.user, doc)}
        for doc in documents_qs
    ]

    activity_catalog = [
        {
            'id': act.pk,
            'project_id': act.project_id,
            'label': f'{act.activity_id or act.wbs_code} - {act.name}',
        }
        for act in get_accessible_activities(request.user)
    ]
    log_catalog = [
        {
            'id': log.pk,
            'project_id': log.project_id,
            'label': f'{log.report_date} ({log.quantity_completed} {log.unit or ""})'.strip(),
        }
        for log in DailyProgressLog.objects.filter(project__in=accessible)[:50]
    ]

    return render(
        request,
        'projects/upload_documents.html',
        {
            'page_title': 'Upload Documents',
            'active_nav': 'upload_documents',
            'form': form,
            'doc_rows': doc_rows,
            'activity_catalog': activity_catalog,
            'log_catalog': log_catalog,
            'unread_notification_count': unread_count,
        },
    )


@login_required
def document_download_view(request, doc_pk):
    """Stream an uploaded document only if the user is authorized for its project."""
    accessible = Project.objects.for_user(request.user)
    doc = get_object_or_404(ProjectDocument, pk=doc_pk, project__in=accessible)
    if not doc.file:
        raise Http404('Document file not found.')
    file_handle = open_protected_media_file(
        doc.file,
        missing_message='Document file is missing from storage.',
    )

    return FileResponse(file_handle, as_attachment=True, filename=doc.filename or f'document_{doc.pk}')


@login_required
def document_delete_view(request, doc_pk):
    """Safely delete an uploaded document after authorization check and POST confirmation."""
    accessible = Project.objects.for_user(request.user)
    doc = get_object_or_404(ProjectDocument, pk=doc_pk, project__in=accessible)
    if not can_delete_document(request.user, doc):
        messages.error(request, 'You do not have permission to delete this document.')
        return redirect('projects:upload_documents')

    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        doc_pk_val = doc.pk
        doc_title = doc.title
        doc_project = doc.project
        if doc.file:
            doc.file.delete(save=False)
        doc.delete()
        record_activity_history(
            request.user,
            doc_project,
            'ProjectDocument',
            doc_pk_val,
            ActivityHistory.Action.DELETE,
            f"Deleted document '{doc_title}' from '{doc_project.name}'.",
        )
        ActivityNotification.objects.create(
            project=doc_project,
            actor=request.user,
            category=ActivityNotification.Category.PROJECT,
            title=f"Document '{doc_title}' deleted",
            message=f'Removed file from {doc_project.name}.',
        )
        messages.success(request, f"Document '{doc_title}' has been deleted.")
        next_url = request.POST.get('next')
        if next_url and next_url.startswith('/'):
            return redirect(next_url)
        return redirect('projects:upload_documents')

    return render(
        request,
        'projects/document_confirm_delete.html',
        {
            'page_title': f'Delete {doc.title}',
            'active_nav': 'upload_documents',
            'document': doc,
            'unread_notification_count': unread_count,
        },
    )


@login_required
def submission_history_view(request):
    """Display submission history scoped to the user's authorized projects."""
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)
    submissions = (
        DailyProgressLog.objects.filter(project__in=accessible)
        .select_related('project', 'activity', 'submitted_by')
        .order_by('-report_date', '-created_at')[:50]
    )
    return render(
        request,
        'projects/submission_history.html',
        {
            'page_title': 'Submission History',
            'active_nav': 'dashboard',
            'submissions': submissions,
            'unread_notification_count': unread_count,
        },
    )


@login_required
def notifications_view(request):
    """Protected Notifications & Activity History feed scoped to user permissions."""
    context = build_notifications_context(request.user, request.GET, per_page=12)
    return render(request, 'projects/notifications.html', context)


@login_required
@require_POST
def mark_single_notification_read_view(request, notif_pk):
    """Mark a single accessible notification as read for the logged-in user."""
    accessible = Project.objects.for_user(request.user)
    notif = get_object_or_404(get_accessible_notifications(request.user, accessible), pk=notif_pk)
    NotificationReadReceipt.objects.get_or_create(notification=notif, user=request.user)
    if notif.recipient_id == request.user.id and not notif.is_read:
        notif.is_read = True
        notif.read_at = timezone.now()
        notif.save(update_fields=['is_read', 'read_at'])
    messages.success(request, 'Notification marked as read.')
    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('projects:notifications')


@login_required
@require_POST
def mark_notifications_read_view(request):
    """Mark all accessible notifications as read for the logged-in user."""
    accessible = Project.objects.for_user(request.user)
    visible = list(get_accessible_notifications(request.user, accessible))
    now = timezone.now()

    existing_ids = set(
        NotificationReadReceipt.objects.filter(user=request.user).values_list(
            'notification_id', flat=True
        )
    )
    to_create = [
        NotificationReadReceipt(notification=n, user=request.user)
        for n in visible
        if n.pk not in existing_ids
    ]
    if to_create:
        NotificationReadReceipt.objects.bulk_create(to_create, ignore_conflicts=True)

    ActivityNotification.objects.filter(
        recipient=request.user, is_read=False
    ).update(is_read=True, read_at=now)

    messages.success(request, 'All notifications marked as read.')
    return redirect('projects:notifications')
