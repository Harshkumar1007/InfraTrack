from django.contrib import admin

from .models import (
    ActivityHistory,
    ActivityMatch,
    ActivityNotification,
    DailyProgressLog,
    NotificationReadReceipt,
    ProgressReview,
    Project,
    ProjectAssignment,
    ProjectDocument,
    ScheduleActivity,
)


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'client_organization', 'status', 'start_date', 'end_date', 'manager')
    list_filter = ('status', 'start_date', 'end_date')
    search_fields = ('code', 'name', 'client_organization', 'location')


@admin.register(ProjectAssignment)
class ProjectAssignmentAdmin(admin.ModelAdmin):
    list_display = ('project', 'user', 'role_on_project', 'is_active', 'assigned_by', 'assigned_at')
    list_filter = ('role_on_project', 'is_active')
    search_fields = ('project__name', 'project__code', 'user__username', 'user__email')


@admin.register(ScheduleActivity)
class ScheduleActivityAdmin(admin.ModelAdmin):
    list_display = (
        'activity_id',
        'wbs_code',
        'name',
        'project',
        'assigned_supervisor',
        'status',
        'planned_start',
        'planned_end',
        'weight',
        'planned_quantity',
        'unit',
    )
    list_filter = ('project', 'status')
    search_fields = ('activity_id', 'wbs_code', 'name', 'project__name')


@admin.register(DailyProgressLog)
class DailyProgressLogAdmin(admin.ModelAdmin):
    list_display = ('project', 'activity', 'submitted_by', 'report_date', 'quantity_completed', 'status', 'needs_review')
    list_filter = ('status', 'needs_review', 'report_date', 'project')
    search_fields = ('project__name', 'activity__name', 'work_description', 'notes')


@admin.register(ActivityMatch)
class ActivityMatchAdmin(admin.ModelAdmin):
    list_display = ('progress_log', 'suggested_activity', 'rank', 'confidence_score', 'match_method', 'is_selected')
    list_filter = ('match_method', 'is_selected')


@admin.register(ProgressReview)
class ProgressReviewAdmin(admin.ModelAdmin):
    list_display = ('progress_log', 'reviewer', 'previous_status', 'new_status', 'assigned_activity', 'reviewed_at')
    list_filter = ('new_status', 'reviewed_at')


@admin.register(ActivityNotification)
class ActivityNotificationAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'project', 'actor', 'recipient', 'is_read', 'created_at')
    list_filter = ('category', 'is_read', 'created_at')
    search_fields = ('title', 'message')


@admin.register(NotificationReadReceipt)
class NotificationReadReceiptAdmin(admin.ModelAdmin):
    list_display = ('notification', 'user', 'read_at')


@admin.register(ProjectDocument)
class ProjectDocumentAdmin(admin.ModelAdmin):
    list_display = ('title', 'project', 'document_type', 'file_size', 'uploaded_by', 'created_at')
    list_filter = ('document_type', 'created_at', 'project')
    search_fields = ('title', 'notes', 'project__name')


@admin.register(ActivityHistory)
class ActivityHistoryAdmin(admin.ModelAdmin):
    list_display = ('action', 'entity_type', 'entity_id', 'project', 'user', 'summary', 'created_at')
    list_filter = ('action', 'entity_type', 'created_at')
    search_fields = ('summary', 'entity_type', 'project__name')
