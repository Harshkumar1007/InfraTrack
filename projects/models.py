import os
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class ProjectQuerySet(models.QuerySet):
    def for_user(self, user):
        """Restrict project visibility to what the logged-in user is permitted to view."""
        if not user or not user.is_authenticated:
            return self.none()
        if user.is_superuser or user.role == user.Role.ADMIN:
            return self
        if user.role == user.Role.PROJECT_MANAGER:
            return self.filter(
                Q(manager=user)
                | Q(created_by=user)
                | Q(
                    assignments__user=user,
                    assignments__role_on_project=ProjectAssignment.ProjectRole.MANAGER,
                    assignments__is_active=True,
                )
            ).distinct()
        return self.filter(
            Q(supervisors=user)
            | Q(
                assignments__user=user,
                assignments__role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
                assignments__is_active=True,
            )
        ).distinct()


class Project(models.Model):
    """Core infrastructure project bridging planned schedules and field execution."""

    class Status(models.TextChoices):
        PLANNING = 'planning', 'Planning'
        ACTIVE = 'active', 'Active'
        ON_HOLD = 'on_hold', 'On Hold'
        COMPLETED = 'completed', 'Completed'

    name = models.CharField(max_length=200)
    code = models.CharField(max_length=40, unique=True)
    client_organization = models.CharField(max_length=200, blank=True)
    location = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    start_date = models.DateField()
    end_date = models.DateField()
    budget = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    cover_image = models.ImageField(upload_to='projects/covers/', null=True, blank=True)

    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='managed_projects',
    )
    supervisors = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='assigned_projects',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_projects',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProjectQuerySet.as_manager()

    class Meta:
        ordering = ['-updated_at', 'name']
        indexes = [
            models.Index(fields=['status', 'end_date']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F('start_date')),
                name='project_end_gte_start',
            ),
        ]

    def __str__(self):
        return f'{self.code} - {self.name}'

    def get_active_supervisors(self):
        """Return active Site Supervisors assigned via M2M or active ProjectAssignment."""
        from django.contrib.auth import get_user_model

        user_model = get_user_model()
        assigned_ids = set(self.supervisors.values_list('id', flat=True))
        assigned_ids.update(
            self.assignments.filter(
                role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
                is_active=True,
            ).values_list('user_id', flat=True)
        )
        if not assigned_ids:
            return user_model.objects.none()
        return user_model.objects.filter(pk__in=assigned_ids, is_active=True).order_by(
            'first_name', 'username'
        )

    def calculate_planned_progress(self, as_of_date=None):
        """Calculate expected planned percentage from schedule activities (or dates)."""
        if self.status == self.Status.COMPLETED:
            return 100.0

        as_of = as_of_date or timezone.localdate()
        activities = list(self.activities.all())
        if activities:
            total_weight = sum(float(a.weight) for a in activities if a.weight > 0)
            weighted_sum = 0.0
            for act in activities:
                w = float(act.weight) if total_weight > 0 else 1.0
                weighted_sum += act.planned_percent_at(as_of) * w
            denom = total_weight if total_weight > 0 else float(len(activities))
            return round(min(100.0, max(0.0, weighted_sum / denom)), 1)

        if as_of < self.start_date:
            return 0.0
        if as_of >= self.end_date:
            return 100.0
        total_days = max(1, (self.end_date - self.start_date).days + 1)
        elapsed_days = (as_of - self.start_date).days + 1
        return round(min(100.0, max(0.0, (elapsed_days / total_days) * 100.0)), 1)

    def calculate_actual_progress(self, date_from=None, date_to=None):
        """
        Calculate approved actual completion percentage from linked schedule activities.
        Only approved and link-verified (needs_review=False) daily progress logs count.
        """
        if self.status == self.Status.COMPLETED and date_from is None and date_to is None:
            return 100.0

        activities = list(self.activities.all())
        if activities:
            total_weight = sum(float(a.weight) for a in activities if a.weight > 0)
            weighted_sum = 0.0
            for act in activities:
                w = float(act.weight) if total_weight > 0 else 1.0
                weighted_sum += act.actual_percent_in_range(date_from=date_from, date_to=date_to) * w
            denom = total_weight if total_weight > 0 else float(len(activities))
            return round(min(100.0, max(0.0, weighted_sum / denom)), 1)

        logs = [
            log
            for log in self.progress_logs.all()
            if log.is_counted_for_actual()
            and (date_from is None or log.report_date >= date_from)
            and (date_to is None or log.report_date <= date_to)
        ]
        if logs:
            total_inc = sum(float(log.progress_increment) for log in logs)
            return round(min(100.0, max(0.0, total_inc)), 1)
        return 100.0 if self.status == self.Status.COMPLETED else 0.0

    def is_delayed(self, as_of_date=None, planned_override=None, actual_override=None):
        """Return True if execution lags planned progress or the project passed end_date."""
        if self.status == self.Status.COMPLETED:
            return False

        as_of = as_of_date or timezone.localdate()
        planned = (
            planned_override
            if planned_override is not None
            else self.calculate_planned_progress(as_of_date=as_of)
        )
        actual = (
            actual_override
            if actual_override is not None
            else self.calculate_actual_progress(date_to=as_of)
        )
        if as_of > self.end_date and actual < 100.0:
            return True
        return (planned - actual) >= 5.0

    def schedule_health_label(self, as_of_date=None, planned_override=None, actual_override=None):
        if self.status == self.Status.COMPLETED:
            return 'Completed'
        if self.is_delayed(
            as_of_date=as_of_date,
            planned_override=planned_override,
            actual_override=actual_override,
        ):
            return 'Delayed'
        if self.status == self.Status.ACTIVE:
            return 'On Track'
        return self.get_status_display()


class ProjectAssignment(models.Model):
    """Explicit role-based assignment of users (managers/supervisors) to a Project."""

    class ProjectRole(models.TextChoices):
        MANAGER = 'manager', 'Project Manager'
        SUPERVISOR = 'supervisor', 'Site Supervisor'

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='assignments',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='project_assignments',
    )
    role_on_project = models.CharField(
        max_length=20,
        choices=ProjectRole.choices,
        default=ProjectRole.SUPERVISOR,
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_assignments',
    )
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-assigned_at']
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'user', 'role_on_project'],
                name='unique_project_user_role_assignment',
            ),
        ]

    def __str__(self):
        return f'{self.user} -> {self.project.code} ({self.get_role_on_project_display()})'


class ScheduleActivity(models.Model):
    """Planned WBS/schedule task linked to real-time daily execution logs."""

    class ActivityStatus(models.TextChoices):
        NOT_STARTED = 'not_started', 'Not Started'
        IN_PROGRESS = 'in_progress', 'In Progress'
        COMPLETED = 'completed', 'Completed'
        DELAYED = 'delayed', 'Delayed'

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='activities',
    )
    activity_id = models.CharField(max_length=40, unique=True, null=True, blank=True)
    wbs_code = models.CharField(max_length=40, blank=True)
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    planned_start = models.DateField()
    planned_end = models.DateField()
    weight = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal('1.00'))
    planned_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        default=Decimal('100.00'),
    )
    unit = models.CharField(max_length=32, default='%')
    assigned_supervisor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_activities',
    )
    status = models.CharField(
        max_length=20,
        choices=ActivityStatus.choices,
        default=ActivityStatus.NOT_STARTED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['planned_start', 'id']
        verbose_name_plural = 'Schedule activities'
        indexes = [
            models.Index(fields=['project', 'planned_start']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(planned_end__gte=models.F('planned_start')),
                name='activity_end_gte_start',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.activity_id:
            self.activity_id = self.activity_id.strip().upper()
        elif self.project_id:
            base = (self.project.code or f'PRJ{self.project_id}').strip().upper()
            seq = self.project.activities.count() + 1
            candidate = f'{base}-A{seq:03d}'
            while ScheduleActivity.objects.filter(activity_id__iexact=candidate).exists():
                seq += 1
                candidate = f'{base}-A{seq:03d}'
            self.activity_id = candidate
        if not self.wbs_code and self.activity_id:
            self.wbs_code = self.activity_id
        super().save(*args, **kwargs)

    def __str__(self):
        prefix = self.activity_id or self.wbs_code
        return f'{prefix} - {self.name} ({self.project.code})' if prefix else f'{self.name} ({self.project.code})'

    @property
    def planned_duration_days(self):
        return max(1, (self.planned_end - self.planned_start).days + 1)

    def planned_percent_at(self, as_of_date=None):
        as_of = as_of_date or timezone.localdate()
        if as_of < self.planned_start:
            return 0.0
        if as_of >= self.planned_end:
            return 100.0
        total_days = max(1, (self.planned_end - self.planned_start).days + 1)
        elapsed_days = (as_of - self.planned_start).days + 1
        return min(100.0, max(0.0, (elapsed_days / total_days) * 100.0))

    def actual_percent_in_range(self, date_from=None, date_to=None):
        """
        Compute approved actual completion percentage for this activity.
        Excludes unreviewed (submitted/needs_review) and rejected submissions.
        """
        logs = [
            log
            for log in self.progress_logs.all()
            if log.is_counted_for_actual()
            and (date_from is None or log.report_date >= date_from)
            and (date_to is None or log.report_date <= date_to)
        ]
        if not logs:
            return 0.0

        qty_sum = sum(float(log.quantity_completed) for log in logs)
        planned_qty = float(self.planned_quantity) if self.planned_quantity is not None else 0.0
        if planned_qty > 0 and qty_sum > 0:
            return min(100.0, max(0.0, (qty_sum / planned_qty) * 100.0))

        inc_sum = sum(float(log.progress_increment) for log in logs)
        return min(100.0, max(0.0, inc_sum))

    def get_activity_status(self, as_of_date=None, date_from=None, date_to=None):
        """Return Not Started, In Progress, Completed, or Delayed based on schedule & logs."""
        as_of = as_of_date or timezone.localdate()
        actual = self.actual_percent_in_range(date_from=date_from, date_to=date_to)
        planned = self.planned_percent_at(as_of)

        if actual >= 100.0:
            return 'Completed'
        if (as_of > self.planned_end) or (planned - actual >= 5.0):
            return 'Delayed'
        if actual > 0.0 or as_of >= self.planned_start:
            return 'In Progress'
        return 'Not Started'


class DailyProgressLog(models.Model):
    """Field progress submission linked to a project and schedule activity."""

    class Status(models.TextChoices):
        SUBMITTED = 'submitted', 'Pending Review'
        MATCH_SUGGESTED = 'match_suggested', 'Match Suggested'
        AWAITING_ACTIVITY_REVIEW = 'awaiting_review', 'Awaiting Activity Review'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'

    class MatchMethod(models.TextChoices):
        MANUAL = 'manual', 'Manual Selection'
        EXACT_ID = 'exact_id', 'Exact Activity ID'
        TEXT_HIGH = 'text_high', 'Intelligent Text Match'
        TEXT_UNCERTAIN = 'text_uncertain', 'Uncertain Match (Needs Review)'
        UNMATCHED = 'unmatched', 'Unmatched (Needs Review)'
        REVIEWED = 'reviewed', 'Reviewed & Confirmed'

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='progress_logs',
    )
    activity = models.ForeignKey(
        ScheduleActivity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='progress_logs',
    )
    suggested_activity = models.ForeignKey(
        ScheduleActivity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='suggested_progress_logs',
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='progress_submissions',
    )
    report_date = models.DateField(default=timezone.localdate)
    quantity_completed = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
    )
    unit = models.CharField(max_length=32, blank=True, default='')
    progress_increment = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal('0.00'),
    )
    workforce_count = models.PositiveIntegerField(default=0)
    weather_condition = models.CharField(max_length=60, blank=True)
    work_description = models.TextField(blank=True)
    delay_remarks = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    raw_activity_text = models.CharField(max_length=255, blank=True)
    match_confidence = models.FloatField(default=1.0)
    match_method = models.CharField(
        max_length=32,
        choices=MatchMethod.choices,
        default=MatchMethod.MANUAL,
    )
    needs_review = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_progress_logs',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewer_remarks = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SUBMITTED,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-report_date', '-created_at']
        indexes = [
            models.Index(fields=['project', 'report_date', 'status']),
        ]

    def is_counted_for_actual(self):
        """Only approved, schedule-verified submissions count toward actual progress."""
        return self.status == self.Status.APPROVED and not self.needs_review

    def __str__(self):
        return f'{self.project.code} - {self.report_date} ({self.status})'


class ActivityNotification(models.Model):
    """Audit and notification feed for recent project events."""

    class Category(models.TextChoices):
        PROGRESS = 'progress', 'Daily Progress'
        PROJECT = 'project', 'Project Update'
        SCHEDULE = 'schedule', 'Schedule Update'
        REPORT = 'report', 'Report / Analytics'
        ALERT = 'alert', 'Delay Alert'
        SYSTEM = 'system', 'System'

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
    )
    activity = models.ForeignKey(
        ScheduleActivity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications',
    )
    progress_log = models.ForeignKey(
        DailyProgressLog,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='activity_events',
    )
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
    )
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.PROJECT,
    )
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read', 'created_at']),
        ]

    def get_target_url(self):
        """Return the deep-link URL to the related progress record, activity, or project."""
        if not self.project_id:
            return None
        from django.urls import reverse

        base = reverse('projects:project_detail', kwargs={'pk': self.project_id})
        if self.progress_log_id:
            return f'{base}?tab=progress'
        if self.activity_id:
            return f'{base}?tab=schedule'
        return base

    def __str__(self):
        return self.title


class NotificationReadReceipt(models.Model):
    """Track per-user read state for shared project notifications."""

    notification = models.ForeignKey(
        ActivityNotification,
        on_delete=models.CASCADE,
        related_name='read_receipts',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notification_read_receipts',
    )
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('notification', 'user')

    def __str__(self):
        return f'{self.user_id} read {self.notification_id}'


class ProjectDocument(models.Model):
    """Site evidence document or photo linked to a project and optional activity/log."""

    class DocumentType(models.TextChoices):
        SITE_REPORT = 'site_report', 'Site Report'
        PHOTO = 'photo', 'Site Photo'
        INSPECTION = 'inspection', 'Inspection Report'
        DRAWING = 'drawing', 'Drawing / Blueprint'
        SAFETY = 'safety', 'Safety Checklist'
        OTHER = 'other', 'Other Document'

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='documents',
    )
    activity = models.ForeignKey(
        ScheduleActivity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='documents',
    )
    progress_log = models.ForeignKey(
        DailyProgressLog,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='documents',
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='uploaded_documents',
    )
    title = models.CharField(max_length=200)
    document_type = models.CharField(
        max_length=24,
        choices=DocumentType.choices,
        default=DocumentType.SITE_REPORT,
    )
    file = models.FileField(upload_to='projects/documents/')
    file_size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['project', 'created_at']),
        ]

    def save(self, *args, **kwargs):
        if self.file and not self.file_size:
            try:
                self.file_size = self.file.size
            except (OSError, ValueError):
                pass
        super().save(*args, **kwargs)

    @property
    def filename(self):
        return os.path.basename(self.file.name) if self.file and self.file.name else ''

    @property
    def is_image(self):
        ext = os.path.splitext(self.filename)[1].lower()
        return ext in {'.jpg', '.jpeg', '.png', '.webp', '.gif'}

    def __str__(self):
        return f'{self.title} ({self.project.code})'


class ActivityMatch(models.Model):
    """Ranked intelligent schedule-linking suggestion for a DailyProgressLog."""

    progress_log = models.ForeignKey(
        DailyProgressLog,
        on_delete=models.CASCADE,
        related_name='activity_matches',
    )
    suggested_activity = models.ForeignKey(
        ScheduleActivity,
        on_delete=models.CASCADE,
        related_name='match_candidates',
    )
    confidence_score = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal('0.0000'),
    )
    match_method = models.CharField(
        max_length=32,
        choices=DailyProgressLog.MatchMethod.choices,
        default=DailyProgressLog.MatchMethod.TEXT_UNCERTAIN,
    )
    rank = models.PositiveSmallIntegerField(default=1)
    is_selected = models.BooleanField(default=False)
    reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['rank', '-confidence_score']
        constraints = [
            models.UniqueConstraint(
                fields=['progress_log', 'suggested_activity'],
                name='unique_match_per_log_activity',
            ),
        ]

    def __str__(self):
        return f'Log #{self.progress_log_id} -> {self.suggested_activity.activity_id} ({self.confidence_score})'


class ProgressReview(models.Model):
    """Audit record of manager reviews, match confirmations, approvals, and rejections."""

    progress_log = models.ForeignKey(
        DailyProgressLog,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='progress_reviews',
    )
    previous_status = models.CharField(max_length=20, blank=True)
    new_status = models.CharField(max_length=20)
    assigned_activity = models.ForeignKey(
        ScheduleActivity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='review_assignments',
    )
    remarks = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-reviewed_at']

    def __str__(self):
        return f'Review Log #{self.progress_log_id}: {self.previous_status} -> {self.new_status}'


class ActivityHistory(models.Model):
    """Immutable audit log of system and project actions across InfraTrack."""

    class Action(models.TextChoices):
        CREATE = 'create', 'Created'
        UPDATE = 'update', 'Updated'
        DELETE = 'delete', 'Deleted'
        ASSIGN = 'assign', 'Assigned'
        SUBMIT = 'submit', 'Submitted'
        REVIEW = 'review', 'Reviewed'
        APPROVE = 'approve', 'Approved'
        REJECT = 'reject', 'Rejected'
        UPLOAD = 'upload', 'Uploaded'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='audit_actions',
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='history_entries',
    )
    entity_type = models.CharField(max_length=50)
    entity_id = models.PositiveIntegerField(null=True, blank=True)
    action = models.CharField(max_length=24, choices=Action.choices)
    summary = models.CharField(max_length=255)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'Activity histories'
        indexes = [
            models.Index(fields=['project', 'created_at']),
        ]

    def __str__(self):
        return f'[{self.action}] {self.summary}'


# Canonical aliases matching architecture documentation
DailyProgress = DailyProgressLog
Notification = ActivityNotification
