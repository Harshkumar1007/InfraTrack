from datetime import date, timedelta

from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from .models import (
    ActivityHistory,
    ActivityNotification,
    DailyProgressLog,
    NotificationReadReceipt,
    Project,
    ProjectAssignment,
    ProjectDocument,
    ScheduleActivity,
)


def record_activity_history(user, project, entity_type, entity_id, action, summary, metadata=None):
    """Persist an immutable ActivityHistory audit entry for project or system actions."""
    return ActivityHistory.objects.create(
        user=user if (user and getattr(user, 'is_authenticated', False)) else None,
        project=project,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        summary=summary[:255],
        metadata=metadata or {},
    )


def emit_approaching_deadline_alerts(projects_qs=None, days_ahead=7):
    """Create deduplicated deadline alerts for non-completed projects ending soon."""
    today = timezone.localdate()
    horizon = today + timedelta(days=days_ahead)
    qs = projects_qs if projects_qs is not None else Project.objects.all()
    candidates = qs.filter(
        status__in=[Project.Status.PLANNING, Project.Status.ACTIVE],
        end_date__gte=today,
        end_date__lte=horizon,
    )
    created_alerts = []
    for project in candidates:
        if project.calculate_actual_progress() >= 100.0:
            continue
        title = f"Project deadline approaching: '{project.name}'"
        already_logged = ActivityNotification.objects.filter(
            project=project,
            category=ActivityNotification.Category.ALERT,
            title=title,
        ).exists()
        if not already_logged:
            days_left = (project.end_date - today).days
            created_alerts.append(
                ActivityNotification.objects.create(
                    project=project,
                    category=ActivityNotification.Category.ALERT,
                    title=title,
                    message=f'Project {project.code} is due on {project.end_date:%d-%m-%Y} ({days_left} day(s) left).',
                )
            )
    return created_alerts


def can_create_project(user):
    return bool(user and user.is_authenticated and (user.is_admin_role or user.is_project_manager_role))


def can_edit_project(user, project):
    if not user or not user.is_authenticated:
        return False
    if user.is_admin_role:
        return True
    return user.is_project_manager_role and (
        project.manager_id == user.id or project.created_by_id == user.id
    )


def can_delete_project(user, project):
    if not user or not user.is_authenticated:
        return False
    if user.is_admin_role:
        return True
    return user.is_project_manager_role and project.created_by_id == user.id


def can_delete_document(user, document):
    if not user or not user.is_authenticated:
        return False
    if user.is_admin_role:
        return True
    if can_edit_project(user, document.project):
        return True
    return document.uploaded_by_id == user.id


def get_accessible_activities(user, project=None):
    """
    Return ScheduleActivity queryset permitted for user.
    Site supervisors only see activities assigned to them or open to all project supervisors.
    """
    accessible_projects = Project.objects.for_user(user)
    qs = ScheduleActivity.objects.filter(project__in=accessible_projects).select_related(
        'project', 'assigned_supervisor'
    )
    if project is not None:
        qs = qs.filter(project=project)
    if user.is_site_supervisor_role:
        qs = qs.filter(Q(assigned_supervisor=user) | Q(assigned_supervisor__isnull=True))
    return qs


def sync_project_assignments(project, acting_user=None):
    """
    Synchronize ProjectAssignment rows for project.manager and project.supervisors.
    Prevents duplicate rows and safely deactivates removed assignments (is_active=False).
    Returns a list of (User, role_label) pairs newly activated/assigned.
    """
    newly_assigned = []
    with transaction.atomic():
        # 1. Manager assignment
        manager_id = project.manager_id
        ProjectAssignment.objects.filter(
            project=project,
            role_on_project=ProjectAssignment.ProjectRole.MANAGER,
            is_active=True,
        ).exclude(user_id=manager_id).update(is_active=False)

        if manager_id:
            mgr_assign, created = ProjectAssignment.objects.get_or_create(
                project=project,
                user_id=manager_id,
                role_on_project=ProjectAssignment.ProjectRole.MANAGER,
                defaults={'assigned_by': acting_user, 'is_active': True},
            )
            if created or not mgr_assign.is_active:
                mgr_assign.is_active = True
                mgr_assign.assigned_by = acting_user or mgr_assign.assigned_by
                mgr_assign.save(update_fields=['is_active', 'assigned_by'])
                newly_assigned.append((project.manager, 'Project Manager'))

        # 2. Supervisor assignments
        supervisor_ids = list(project.supervisors.values_list('id', flat=True))
        ProjectAssignment.objects.filter(
            project=project,
            role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
            is_active=True,
        ).exclude(user_id__in=supervisor_ids).update(is_active=False)

        for sup in project.supervisors.all():
            sup_assign, created = ProjectAssignment.objects.get_or_create(
                project=project,
                user=sup,
                role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
                defaults={'assigned_by': acting_user, 'is_active': True},
            )
            if created or not sup_assign.is_active:
                sup_assign.is_active = True
                sup_assign.assigned_by = acting_user or sup_assign.assigned_by
                sup_assign.save(update_fields=['is_active', 'assigned_by'])
                newly_assigned.append((sup, 'Site Supervisor'))

    return newly_assigned


def _parse_iso_date(raw_value):
    if not raw_value:
        return None
    try:
        return date.fromisoformat(raw_value.strip())
    except (ValueError, AttributeError):
        return None


def get_accessible_notifications(user, accessible_projects):
    """Return notifications visible to the current user based on role and projects."""
    qs = ActivityNotification.objects.select_related(
        'project', 'activity', 'progress_log', 'actor', 'recipient'
    )
    if user.is_superuser or user.role == user.Role.ADMIN:
        return qs.filter(
            Q(recipient=user) | Q(recipient__isnull=True) | Q(project__in=accessible_projects)
        ).distinct()
    qs = qs.filter(
        Q(recipient=user) | Q(recipient__isnull=True, project__in=accessible_projects)
    )
    if user.is_site_supervisor_role:
        qs = qs.filter(
            Q(activity__isnull=True)
            | Q(activity__assigned_supervisor=user)
            | Q(activity__assigned_supervisor__isnull=True)
        )
    return qs.distinct()


def get_unread_notification_count(user, accessible_projects):
    """Count notifications still unread for this specific user."""
    qs = get_accessible_notifications(user, accessible_projects)
    read_ids = NotificationReadReceipt.objects.filter(user=user).values_list(
        'notification_id', flat=True
    )
    return qs.filter(is_read=False).exclude(pk__in=read_ids).count()


def build_notifications_context(user, query_params, per_page=12):
    """Build filterable, paginated Notifications & Activity History context for user."""
    accessible = Project.objects.for_user(user)
    base_qs = get_accessible_notifications(user, accessible)

    category_filter = (query_params.get('category') or '').strip()
    read_filter = (query_params.get('read_status') or '').strip()
    date_from = _parse_iso_date(query_params.get('date_from'))
    date_to = _parse_iso_date(query_params.get('date_to'))

    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from

    read_receipt_ids = set(
        NotificationReadReceipt.objects.filter(user=user).values_list('notification_id', flat=True)
    )

    qs = base_qs
    if category_filter in dict(ActivityNotification.Category.choices):
        qs = qs.filter(category=category_filter)
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    rows = []
    for notif in qs:
        user_has_read = notif.is_read or (notif.pk in read_receipt_ids)
        if read_filter == 'unread' and user_has_read:
            continue
        if read_filter == 'read' and not user_has_read:
            continue
        rows.append(
            {
                'notification': notif,
                'is_read_for_user': user_has_read,
                'target_url': notif.get_target_url(),
            }
        )

    paginator = Paginator(rows, per_page)
    page_obj = paginator.get_page(query_params.get('page'))
    unread_count = get_unread_notification_count(user, accessible)

    preserved = query_params.copy()
    preserved.pop('page', None)

    history_qs = ActivityHistory.objects.select_related('user', 'project')
    if user.is_superuser or user.role == user.Role.ADMIN:
        history_qs = history_qs.filter(Q(project__in=accessible) | Q(project__isnull=True))
    else:
        history_qs = history_qs.filter(project__in=accessible)
    if date_from:
        history_qs = history_qs.filter(created_at__date__gte=date_from)
    if date_to:
        history_qs = history_qs.filter(created_at__date__lte=date_to)
    activity_history_entries = list(history_qs[:20])

    return {
        'page_title': 'Notifications & Activity History',
        'active_nav': 'notifications',
        'page_obj': page_obj,
        'notification_rows': page_obj.object_list,
        'activity_history_entries': activity_history_entries,
        'unread_notification_count': unread_count,
        'category_choices': ActivityNotification.Category.choices,
        'category_filter': category_filter,
        'read_filter': read_filter,
        'date_from': date_from.isoformat() if date_from else '',
        'date_to': date_to.isoformat() if date_to else '',
        'query_string': preserved.urlencode(),
    }


def _build_project_row(project, user, as_of_date, date_from=None, date_to=None):
    planned = project.calculate_planned_progress(as_of_date=as_of_date)
    actual = project.calculate_actual_progress(date_from=date_from, date_to=date_to)
    delayed = project.is_delayed(
        as_of_date=as_of_date,
        planned_override=planned,
        actual_override=actual,
    )
    health_label = project.schedule_health_label(
        as_of_date=as_of_date,
        planned_override=planned,
        actual_override=actual,
    )
    return {
        'project': project,
        'planned_progress': planned,
        'actual_progress': actual,
        'variance': round(actual - planned, 1),
        'is_delayed': delayed,
        'health_label': health_label,
        'activity_count': len(project.activities.all()),
        'can_edit': can_edit_project(user, project),
        'can_delete': can_delete_project(user, project),
    }


def _compute_weighted_portfolio_totals(project_list, as_of_date, date_from=None, date_to=None):
    """
    Compute weight-normalized planned and approved actual progress across projects.

    Each ScheduleActivity contributes proportionally to its configured weight so
    heavy activities are never averaged blindly alongside minor tasks. Projects
    without activities yet fall back to a standard 100.0 portfolio weight.
    """
    total_weight = 0.0
    weighted_planned = 0.0
    weighted_actual = 0.0

    for project in project_list:
        activities = list(project.activities.all())
        if activities:
            act_weight_sum = sum(float(a.weight) for a in activities if a.weight > 0)
            for act in activities:
                w = float(act.weight) if act_weight_sum > 0 else 1.0
                total_weight += w
                weighted_planned += act.planned_percent_at(as_of_date) * w
                weighted_actual += (
                    act.actual_percent_in_range(date_from=date_from, date_to=date_to) * w
                )
        else:
            fallback_w = 100.0
            total_weight += fallback_w
            weighted_planned += project.calculate_planned_progress(as_of_date=as_of_date) * fallback_w
            weighted_actual += (
                project.calculate_actual_progress(date_from=date_from, date_to=date_to)
                * fallback_w
            )

    if total_weight <= 0:
        return 0.0, 0.0
    overall_planned = round(min(100.0, max(0.0, weighted_planned / total_weight)), 1)
    overall_actual = round(min(100.0, max(0.0, weighted_actual / total_weight)), 1)
    return overall_planned, overall_actual


def build_main_dashboard_context(user, query_params):
    """Compute all Main Dashboard KPIs, Chart.js series, rows, and activity feed from DB."""
    accessible_projects = Project.objects.for_user(user).select_related('manager').prefetch_related(
        'activities__progress_logs',
        'progress_logs',
    )

    selected_project_id = (query_params.get('project') or '').strip()
    date_from = _parse_iso_date(query_params.get('date_from'))
    date_to = _parse_iso_date(query_params.get('date_to'))
    as_of_date = date_to or timezone.localdate()

    filtered_projects = accessible_projects
    if selected_project_id.isdigit():
        filtered_projects = filtered_projects.filter(pk=int(selected_project_id))

    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
        as_of_date = date_to

    if date_from:
        filtered_projects = filtered_projects.filter(end_date__gte=date_from)
    if date_to:
        filtered_projects = filtered_projects.filter(start_date__lte=date_to)

    project_list = list(filtered_projects)

    project_rows = []
    active_count = 0
    completed_count = 0
    delayed_count = 0
    on_track_count = 0

    for project in project_list:
        row = _build_project_row(
            project,
            user=user,
            as_of_date=as_of_date,
            date_from=date_from,
            date_to=date_to,
        )
        if project.status == Project.Status.ACTIVE:
            active_count += 1
        elif project.status == Project.Status.COMPLETED:
            completed_count += 1

        if row['is_delayed']:
            delayed_count += 1
        elif project.status in (Project.Status.ACTIVE, Project.Status.COMPLETED):
            on_track_count += 1

        project_rows.append(row)

    total_projects = len(project_rows)
    overall_planned, overall_actual = _compute_weighted_portfolio_totals(
        project_list,
        as_of_date=as_of_date,
        date_from=date_from,
        date_to=date_to,
    )
    overall_actual_int = int(round(overall_actual))

    from django.contrib.auth import get_user_model

    total_registered_users = get_user_model().objects.count()
    pending_review_count = (
        DailyProgressLog.objects.filter(project__in=project_list)
        .filter(Q(status=DailyProgressLog.Status.SUBMITTED) | Q(needs_review=True))
        .distinct()
        .count()
    )
    dashboard_activity_summary = {
        'total': 0,
        'completed': 0,
        'in_progress': 0,
        'delayed': 0,
        'not_started': 0,
    }
    for project in project_list:
        for act in project.activities.all():
            dashboard_activity_summary['total'] += 1
            st = act.get_activity_status(as_of_date=as_of_date, date_from=date_from, date_to=date_to)
            if st == 'Completed':
                dashboard_activity_summary['completed'] += 1
            elif st == 'Delayed':
                dashboard_activity_summary['delayed'] += 1
            elif st == 'In Progress':
                dashboard_activity_summary['in_progress'] += 1
            else:
                dashboard_activity_summary['not_started'] += 1

    notifications_qs = get_accessible_notifications(user, accessible_projects)
    unread_notification_count = get_unread_notification_count(user, accessible_projects)

    recent_qs = notifications_qs
    if selected_project_id.isdigit():
        recent_qs = recent_qs.filter(project_id=int(selected_project_id))
    if date_from:
        recent_qs = recent_qs.filter(created_at__date__gte=date_from)
    if date_to:
        recent_qs = recent_qs.filter(created_at__date__lte=date_to)

    recent_activities = list(recent_qs[:5])

    chart_payload = {
        'overallActual': overall_actual,
        'overallRemaining': round(max(0.0, 100.0 - overall_actual), 1),
        'overallPlanned': overall_planned,
        'labels': [row['project'].name for row in project_rows[:8]],
        'plannedSeries': [row['planned_progress'] for row in project_rows[:8]],
        'actualSeries': [row['actual_progress'] for row in project_rows[:8]],
    }

    return {
        'page_title': 'Main Dashboard',
        'active_nav': 'dashboard',
        'total_registered_users': total_registered_users,
        'pending_review_count': pending_review_count,
        'dashboard_activity_summary': dashboard_activity_summary,
        'total_projects': total_projects,
        'active_projects': active_count,
        'completed_projects': completed_count,
        'on_track_projects': on_track_count,
        'delayed_projects': delayed_count,
        'overall_planned_progress': overall_planned,
        'overall_actual_progress': overall_actual,
        'overall_actual_int': overall_actual_int,
        'project_rows': project_rows,
        'delayed_project_rows': [row for row in project_rows if row['is_delayed']],
        'recent_activities': recent_activities,
        'unread_notification_count': unread_notification_count,
        'filter_projects': list(accessible_projects),
        'selected_project_id': int(selected_project_id) if selected_project_id.isdigit() else None,
        'date_from': date_from.isoformat() if date_from else '',
        'date_to': date_to.isoformat() if date_to else '',
        'chart_payload': chart_payload,
    }


def _build_time_series(project_list, date_from, date_to, as_of_date):
    """Build planned vs. approved actual progress points across time from DB records."""
    if not project_list:
        return [], [], []

    min_start = min(p.start_date for p in project_list)
    window_start = max(min_start, date_from) if date_from else min_start
    window_end = date_to or as_of_date
    if window_end < window_start:
        window_end = window_start

    span_days = (window_end - window_start).days
    num_points = 7
    if span_days <= 0:
        checkpoints = [window_start]
    else:
        step = max(1, span_days // (num_points - 1))
        checkpoints = []
        cursor = window_start
        while cursor < window_end and len(checkpoints) < num_points - 1:
            checkpoints.append(cursor)
            cursor = cursor + timedelta(days=step)
        checkpoints.append(window_end)

    labels = [dt.strftime('%d %b') for dt in checkpoints]
    planned_series = []
    actual_series = []
    for point_date in checkpoints:
        p_val, a_val = _compute_weighted_portfolio_totals(
            project_list,
            as_of_date=point_date,
            date_from=date_from,
            date_to=point_date,
        )
        planned_series.append(p_val)
        actual_series.append(a_val)

    return labels, planned_series, actual_series


def build_analytics_context(user, query_params):
    """Build full Progress Analytics & Reports context from schedule & approved logs."""
    base = build_main_dashboard_context(user, query_params)
    accessible_projects = Project.objects.for_user(user).select_related('manager').prefetch_related(
        'activities__progress_logs',
        'progress_logs__submitted_by',
        'progress_logs__activity',
    )

    selected_project_id = base['selected_project_id']
    date_from = _parse_iso_date(base['date_from'])
    date_to = _parse_iso_date(base['date_to'])
    as_of_date = date_to or timezone.localdate()

    filtered_projects = accessible_projects
    if selected_project_id:
        filtered_projects = filtered_projects.filter(pk=selected_project_id)
    if date_from:
        filtered_projects = filtered_projects.filter(end_date__gte=date_from)
    if date_to:
        filtered_projects = filtered_projects.filter(start_date__lte=date_to)

    project_list = list(filtered_projects)

    activity_rows = []
    status_counts = {
        'Completed': 0,
        'In Progress': 0,
        'Delayed': 0,
        'Not Started': 0,
    }

    for row in base['project_rows']:
        project = row['project']
        delayed_for_proj = 0
        total_weight = 0.0
        for act in project.activities.all():
            act_planned = round(act.planned_percent_at(as_of_date), 1)
            act_actual = round(act.actual_percent_in_range(date_from=date_from, date_to=date_to), 1)
            act_variance = round(act_actual - act_planned, 1)
            act_status = act.get_activity_status(
                as_of_date=as_of_date,
                date_from=date_from,
                date_to=date_to,
            )
            status_counts[act_status] = status_counts.get(act_status, 0) + 1
            if act_status == 'Delayed':
                delayed_for_proj += 1
            total_weight += float(act.weight)

            activity_rows.append(
                {
                    'project': project,
                    'activity': act,
                    'weight': float(act.weight),
                    'planned_percent': act_planned,
                    'actual_percent': act_actual,
                    'variance': act_variance,
                    'status_label': act_status,
                }
            )
        row['delayed_activity_count'] = delayed_for_proj
        row['total_weight'] = round(total_weight, 1)

    activity_rows.sort(key=lambda item: (item['activity'].planned_start, item['activity'].id))
    delayed_activities = [item for item in activity_rows if item['status_label'] == 'Delayed']

    logs_qs = (
        DailyProgressLog.objects.filter(project__in=project_list)
        .select_related('project', 'activity', 'submitted_by', 'reviewed_by')
        .prefetch_related('documents')
    )
    if date_from:
        logs_qs = logs_qs.filter(report_date__gte=date_from)
    if date_to:
        logs_qs = logs_qs.filter(report_date__lte=date_to)
    progress_history = list(logs_qs[:40])

    time_labels, time_planned, time_actual = _build_time_series(
        project_list,
        date_from=date_from,
        date_to=date_to,
        as_of_date=as_of_date,
    )

    overall_planned = base['overall_planned_progress']
    overall_actual = base['overall_actual_progress']
    overall_variance = round(overall_actual - overall_planned, 1)

    analytics_chart_payload = {
        'timeLabels': time_labels,
        'timePlanned': time_planned,
        'timeActual': time_actual,
        'statusLabels': ['Completed', 'In Progress', 'Delayed', 'Not Started'],
        'statusValues': [
            status_counts['Completed'],
            status_counts['In Progress'],
            status_counts['Delayed'],
            status_counts['Not Started'],
        ],
        'projectLabels': [row['project'].name for row in base['project_rows'][:10]],
        'projectPlanned': [row['planned_progress'] for row in base['project_rows'][:10]],
        'projectActual': [row['actual_progress'] for row in base['project_rows'][:10]],
    }

    preserved_params = query_params.copy()

    base.update(
        {
            'page_title': 'Project Progress Analytics',
            'active_nav': 'reports',
            'overall_variance': overall_variance,
            'activity_rows': activity_rows,
            'delayed_activities': delayed_activities,
            'total_activity_count': len(activity_rows),
            'delayed_activity_count': len(delayed_activities),
            'status_counts': status_counts,
            'completed_activity_count': status_counts['Completed'],
            'in_progress_activity_count': status_counts['In Progress'],
            'not_started_activity_count': status_counts['Not Started'],
            'progress_history': progress_history,
            'analytics_chart_payload': analytics_chart_payload,
            'export_query_string': preserved_params.urlencode(),
        }
    )
    return base


def build_supervisor_dashboard_context(user, query_params=None):
    """Build Site Supervisor Dashboard context strictly scoped to assigned projects."""
    today = timezone.localdate()
    params = query_params or {}
    selected_project_id = (params.get('project') or '').strip()
    activity_status_filter = (params.get('activity_status') or '').strip()
    date_from = _parse_iso_date(params.get('date_from'))
    date_to = _parse_iso_date(params.get('date_to'))
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from

    assigned_projects = Project.objects.for_user(user).select_related('manager').prefetch_related(
        'activities__progress_logs',
        'progress_logs',
    )

    project_list = list(assigned_projects)
    assigned_project_rows = [
        _build_project_row(proj, user=user, as_of_date=today) for proj in project_list
    ]

    todays_activities = []
    assigned_activities = []
    accessible_acts = get_accessible_activities(user).prefetch_related('progress_logs')
    for act in accessible_acts:
        act_actual = round(act.actual_percent_in_range(), 1)
        act_planned = round(act.planned_percent_at(today), 1)
        act_status = act.get_activity_status(as_of_date=today)
        approved_qty = round(
            sum(
                float(log.quantity_completed)
                for log in act.progress_logs.all()
                if log.is_counted_for_actual()
            ),
            2,
        )
        act_row = {
            'project': act.project,
            'activity': act,
            'planned_percent': act_planned,
            'actual_percent': act_actual,
            'approved_quantity': approved_qty,
            'status_label': act_status,
            'deadline': act.planned_end,
            'is_overdue': act.planned_end < today and act_actual < 100.0,
        }

        matches_filter = True
        if selected_project_id.isdigit() and act.project_id != int(selected_project_id):
            matches_filter = False
        if activity_status_filter and act_status != activity_status_filter:
            matches_filter = False
        if date_from and act.planned_end < date_from:
            matches_filter = False
        if date_to and act.planned_start > date_to:
            matches_filter = False
        if matches_filter:
            assigned_activities.append(act_row)

        is_active_today = act.planned_start <= today <= act.planned_end
        if is_active_today or act_row['is_overdue']:
            todays_activities.append(act_row)

    todays_activities.sort(key=lambda item: (item['deadline'], item['project'].name))
    assigned_activities.sort(key=lambda item: (item['activity'].planned_start, item['project'].name))

    logs_qs = (
        DailyProgressLog.objects.filter(project__in=project_list)
        .filter(Q(submitted_by=user) | Q(project__supervisors=user))
        .select_related('project', 'activity', 'submitted_by')
        .distinct()
    )
    pending_submissions = list(
        logs_qs.filter(Q(status=DailyProgressLog.Status.SUBMITTED) | Q(needs_review=True))[:10]
    )
    approved_count = logs_qs.filter(status=DailyProgressLog.Status.APPROVED).count()
    rejected_count = logs_qs.filter(status=DailyProgressLog.Status.REJECTED).count()
    recent_submissions = list(logs_qs[:10])

    notifications_qs = get_accessible_notifications(user, assigned_projects)
    unread_notification_count = get_unread_notification_count(user, assigned_projects)
    recent_notifications = list(notifications_qs[:5])

    recent_documents = list(
        ProjectDocument.objects.filter(project__in=project_list)
        .select_related('project', 'uploaded_by')[:5]
    )

    return {
        'page_title': 'Site Supervisor Dashboard',
        'active_nav': 'dashboard',
        'today': today,
        'assigned_projects': assigned_project_rows,
        'assigned_project_count': len(assigned_project_rows),
        'todays_activities': todays_activities,
        'assigned_activities': assigned_activities,
        'has_activity_filters': bool(
            selected_project_id.isdigit() or activity_status_filter or date_from or date_to
        ),
        'filter_projects': project_list,
        'selected_project_id': int(selected_project_id) if selected_project_id.isdigit() else None,
        'activity_status_filter': activity_status_filter,
        'date_from': date_from.isoformat() if date_from else '',
        'date_to': date_to.isoformat() if date_to else '',
        'pending_submissions': pending_submissions,
        'pending_count': len(pending_submissions),
        'approved_count': approved_count,
        'rejected_count': rejected_count,
        'recent_submissions': recent_submissions,
        'recent_notifications': recent_notifications,
        'recent_documents': recent_documents,
        'unread_notification_count': unread_notification_count,
    }


def build_project_listing_context(user, query_params, per_page=8):
    """Build searchable, filterable, paginated project listing context."""
    accessible = Project.objects.for_user(user).select_related('manager', 'created_by').prefetch_related(
        'activities__progress_logs',
        'progress_logs',
    )

    search_query = (query_params.get('q') or '').strip()
    status_filter = (query_params.get('status') or '').strip()
    health_filter = (query_params.get('health') or '').strip()
    location_filter = (query_params.get('location') or '').strip()
    sort_by = (query_params.get('sort') or 'recent').strip()

    locations = sorted(
        {
            loc.strip()
            for loc in accessible.exclude(location='').values_list('location', flat=True)
            if loc and loc.strip()
        }
    )

    qs = accessible
    if search_query:
        qs = qs.filter(
            Q(name__icontains=search_query)
            | Q(code__icontains=search_query)
            | Q(location__icontains=search_query)
        )
    if status_filter in dict(Project.Status.choices):
        qs = qs.filter(status=status_filter)
    if location_filter:
        qs = qs.filter(location__iexact=location_filter)

    sort_map = {
        'recent': ('-updated_at', 'name'),
        'name': ('name', 'code'),
        'start_asc': ('start_date', 'name'),
        'end_asc': ('end_date', 'name'),
    }
    qs = qs.order_by(*sort_map.get(sort_by, ('-updated_at', 'name')))

    as_of_date = timezone.localdate()
    all_rows = [_build_project_row(project, user=user, as_of_date=as_of_date) for project in qs]

    if health_filter in ('On Track', 'Delayed', 'Completed'):
        all_rows = [row for row in all_rows if row['health_label'] == health_filter]

    paginator = Paginator(all_rows, per_page)
    page_obj = paginator.get_page(query_params.get('page'))

    unread_count = get_unread_notification_count(user, accessible)

    preserved_params = query_params.copy()
    preserved_params.pop('page', None)

    return {
        'page_title': 'My Projects',
        'active_nav': 'projects',
        'page_obj': page_obj,
        'project_rows': page_obj.object_list,
        'total_matching': paginator.count,
        'can_create': can_create_project(user),
        'search_query': search_query,
        'status_filter': status_filter,
        'health_filter': health_filter,
        'location_filter': location_filter,
        'sort_by': sort_by,
        'status_choices': Project.Status.choices,
        'location_choices': locations,
        'query_string': preserved_params.urlencode(),
        'unread_notification_count': unread_count,
    }


def open_protected_media_file(file_field=None, *, storage=None, name=None, missing_message='Media file is missing from storage.'):
    """Open a Django FileField or storage object safely across local disk and S3-compatible backends."""
    try:
        if file_field is not None:
            if not file_field:
                raise Http404(missing_message)
            return file_field.open('rb')
        if storage is None or not name or not storage.exists(name):
            raise Http404(missing_message)
        return storage.open(name, 'rb')
    except Http404:
        raise
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise Http404(missing_message) from exc
    except Exception as exc:
        error_code = str(getattr(exc, 'response', {}).get('Error', {}).get('Code', ''))
        if error_code in {'404', 'NoSuchKey', 'NotFound'}:
            raise Http404(missing_message) from exc
        raise
