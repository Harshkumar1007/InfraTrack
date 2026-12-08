import os

from django import forms
from django.core.exceptions import ValidationError

from accounts.models import User

from .models import (
    DailyProgressLog,
    Project,
    ProjectAssignment,
    ProjectDocument,
    ScheduleActivity,
)
from .services import get_accessible_activities

ALLOWED_DOCUMENT_EXTENSIONS = {
    '.pdf',
    '.doc',
    '.docx',
    '.xls',
    '.xlsx',
    '.csv',
    '.txt',
    '.jpg',
    '.jpeg',
    '.png',
    '.webp',
}
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024


def validate_uploaded_document(uploaded_file):
    """Validate uploaded file extension and size consistently across forms and views."""
    if not uploaded_file:
        return
    ext = os.path.splitext(uploaded_file.name or '')[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise ValidationError(
            f'Unsupported file type "{ext or "unknown"}". Allowed: PDF, Office docs, CSV/TXT, and JPG/PNG/WEBP images.'
        )
    if hasattr(uploaded_file, 'size'):
        if uploaded_file.size <= 0:
            raise ValidationError('Uploaded file cannot be empty (0 bytes).')
        if uploaded_file.size > MAX_DOCUMENT_BYTES:
            raise ValidationError('File size must be 10 MB or smaller.')


class ProjectForm(forms.ModelForm):
    """Database-backed form for creating and updating InfraTrack projects."""

    MAX_IMAGE_BYTES = 5 * 1024 * 1024

    class Meta:
        model = Project
        fields = (
            'code',
            'name',
            'client_organization',
            'location',
            'status',
            'start_date',
            'end_date',
            'budget',
            'manager',
            'supervisors',
            'description',
            'cover_image',
        )
        widgets = {
            'code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. INF-104'}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Riverside Complex'}),
            'client_organization': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'e.g. Metro Rail Corporation'}
            ),
            'location': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'City / Site Location'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'budget': forms.NumberInput(
                attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0.00'}
            ),
            'manager': forms.Select(attrs={'class': 'form-control'}),
            'supervisors': forms.SelectMultiple(attrs={'class': 'form-control form-multiselect'}),
            'description': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 3,
                    'placeholder': 'Residential and Commercial Complex',
                }
            ),
            'cover_image': forms.ClearableFileInput(
                attrs={
                    'id': 'id_cover_image',
                    'class': 'sr-only-file',
                    'accept': 'image/*',
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields['budget'].required = False
        self.fields['cover_image'].required = False
        self.fields['manager'].queryset = User.objects.filter(
            role__in=[User.Role.ADMIN, User.Role.PROJECT_MANAGER],
            is_active=True,
        ).order_by('first_name', 'username')
        self.fields['manager'].required = False
        self.fields['supervisors'].queryset = User.objects.filter(
            role=User.Role.SITE_SUPERVISOR,
            is_active=True,
        ).order_by('first_name', 'username')
        self.fields['supervisors'].required = False

        if user and not user.is_admin_role and not (self.instance and self.instance.pk):
            self.fields['manager'].initial = user

    def clean_name(self):
        name = ' '.join((self.cleaned_data.get('name') or '').split())
        if len(name) < 2:
            raise ValidationError('Project name must be at least 2 characters.')
        return name

    def clean_code(self):
        code = (self.cleaned_data.get('code') or '').strip().upper()
        if not code:
            raise ValidationError('Project code is required.')
        qs = Project.objects.filter(code__iexact=code)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('A project with this project code already exists.')
        return code

    def clean_budget(self):
        budget = self.cleaned_data.get('budget')
        if budget is None:
            return 0
        if budget < 0:
            raise ValidationError('Budget cannot be negative.')
        return budget

    def clean_cover_image(self):
        image = self.cleaned_data.get('cover_image')
        if image and hasattr(image, 'size') and image.size > self.MAX_IMAGE_BYTES:
            raise ValidationError('Project image must be 5 MB or smaller.')
        return image

    def clean(self):
        cleaned = super().clean()
        start_date = cleaned.get('start_date')
        end_date = cleaned.get('end_date')
        if start_date and end_date and end_date < start_date:
            self.add_error('end_date', 'Expected completion date must be on or after the start date.')
        return cleaned


class ScheduleActivityForm(forms.ModelForm):
    """Form for creating and editing planned WBS schedule activities."""

    class Meta:
        model = ScheduleActivity
        fields = (
            'activity_id',
            'name',
            'description',
            'planned_start',
            'planned_end',
            'planned_quantity',
            'unit',
            'weight',
            'assigned_supervisor',
        )
        widgets = {
            'activity_id': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'e.g. SKY-A001 (leave blank to auto-generate)'}
            ),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Foundation Piling'}),
            'description': forms.Textarea(
                attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Scope and acceptance criteria'}
            ),
            'planned_start': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'planned_end': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'planned_quantity': forms.NumberInput(
                attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': 'e.g. 100'}
            ),
            'unit': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. m3, piles, %'}),
            'weight': forms.NumberInput(
                attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01', 'placeholder': 'e.g. 25'}
            ),
            'assigned_supervisor': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.project = project
        self.fields['activity_id'].required = False
        self.fields['planned_quantity'].required = False
        self.fields['unit'].required = False
        self.fields['assigned_supervisor'].required = False
        self.fields['assigned_supervisor'].empty_label = 'Any Project Supervisor'

        if project is not None:
            allowed_qs = project.get_active_supervisors().filter(role=User.Role.SITE_SUPERVISOR)
            self.fields['assigned_supervisor'].queryset = allowed_qs
        else:
            self.fields['assigned_supervisor'].queryset = User.objects.none()

    def clean_name(self):
        name = ' '.join((self.cleaned_data.get('name') or '').split())
        if len(name) < 2:
            raise ValidationError('Activity name must be at least 2 characters.')
        return name

    def clean_activity_id(self):
        raw_id = (self.cleaned_data.get('activity_id') or '').strip().upper()
        if not raw_id:
            return ''
        qs = ScheduleActivity.objects.filter(activity_id__iexact=raw_id)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('This Activity ID is already in use. Please enter a unique Activity ID.')
        return raw_id

    def clean_planned_quantity(self):
        qty = self.cleaned_data.get('planned_quantity')
        if qty is not None and qty < 0:
            raise ValidationError('Planned quantity cannot be negative.')
        return qty

    def clean_weight(self):
        weight = self.cleaned_data.get('weight')
        if weight is None or weight <= 0:
            raise ValidationError('Activity weight must be greater than zero.')
        return weight

    def clean_assigned_supervisor(self):
        supervisor = self.cleaned_data.get('assigned_supervisor')
        if supervisor is None:
            return None
        if self.project is None:
            raise ValidationError('Project context is required to assign a supervisor.')
        is_assigned = (
            self.project.supervisors.filter(pk=supervisor.pk).exists()
            or ProjectAssignment.objects.filter(
                project=self.project,
                user=supervisor,
                role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
                is_active=True,
            ).exists()
        )
        if not is_assigned or supervisor.role != User.Role.SITE_SUPERVISOR:
            raise ValidationError('Only active supervisors assigned to this project may be selected.')
        return supervisor

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get('planned_start')
        end = cleaned.get('planned_end')
        if start and end and end < start:
            self.add_error('planned_end', 'Planned end date must be on or after the planned start date.')
        if self.project is not None:
            if start and start < self.project.start_date:
                self.add_error(
                    'planned_start',
                    f'Planned start date cannot precede project start date ({self.project.start_date:%d-%m-%Y}).',
                )
            if end and end > self.project.end_date:
                self.add_error(
                    'planned_end',
                    f'Planned end date cannot exceed project end date ({self.project.end_date:%d-%m-%Y}).',
                )
        if not (cleaned.get('unit') or '').strip():
            cleaned['unit'] = '%'
        return cleaned


class ProgressLinkReviewForm(forms.Form):
    """Authorize and confirm/reassign an uncertain schedule link on a progress log."""

    activity = forms.ModelChoiceField(
        queryset=ScheduleActivity.objects.none(),
        required=True,
        widget=forms.Select(attrs={'class': 'filter-control'}),
    )

    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        if project is not None:
            self.fields['activity'].queryset = project.activities.all()


class DailyProgressSubmissionForm(forms.ModelForm):
    """Supervisor daily progress capture form scoped to authorized projects."""

    class Meta:
        model = DailyProgressLog
        fields = (
            'project',
            'activity',
            'raw_activity_text',
            'report_date',
            'quantity_completed',
            'unit',
            'progress_increment',
            'workforce_count',
            'weather_condition',
            'work_description',
            'delay_remarks',
        )
        widgets = {
            'project': forms.Select(attrs={'class': 'form-control', 'id': 'id_progress_project'}),
            'activity': forms.Select(attrs={'class': 'form-control', 'id': 'id_progress_activity'}),
            'raw_activity_text': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'Optional Activity ID (e.g. SKY-A001) if leaving activity blank',
                }
            ),
            'report_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'quantity_completed': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'id': 'id_quantity_completed',
                    'step': '0.01',
                    'min': '0',
                    'placeholder': 'e.g. 450',
                }
            ),
            'unit': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'id': 'id_progress_unit',
                    'placeholder': 'e.g. m3, units, piles',
                }
            ),
            'progress_increment': forms.NumberInput(
                attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100'}
            ),
            'workforce_count': forms.NumberInput(attrs={'class': 'form-control', 'min': '0'}),
            'weather_condition': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'e.g. Clear, Rainy, Windy'}
            ),
            'work_description': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 3,
                    'placeholder': 'Describe the actual work completed today (used for intelligent schedule linking)',
                }
            ),
            'delay_remarks': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 2,
                    'placeholder': 'Remarks about delays, material shortages, or site issues (optional)',
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        allowed_projects = Project.objects.for_user(user)
        self.fields['project'].queryset = allowed_projects
        self.fields['activity'].queryset = get_accessible_activities(user)
        self.fields['activity'].empty_label = 'Auto-detect via Activity ID / Description'
        self.fields['activity'].required = False
        self.fields['raw_activity_text'].required = False
        self.fields['unit'].required = False
        self.fields['progress_increment'].required = False
        self.fields['workforce_count'].required = False
        self.fields['work_description'].required = True

    def clean(self):
        cleaned = super().clean()
        project = cleaned.get('project')
        activity = cleaned.get('activity')
        qty = cleaned.get('quantity_completed') or 0
        inc = cleaned.get('progress_increment') or 0
        desc = (cleaned.get('work_description') or '').strip()

        if activity and project and activity.project_id != project.id:
            self.add_error('activity', 'Selected activity does not belong to the chosen project.')
        if qty < 0:
            self.add_error('quantity_completed', 'Quantity completed cannot be negative.')
        elif qty <= 0 and inc <= 0:
            self.add_error(
                'quantity_completed',
                'Please enter a positive quantity completed (or progress percentage).',
            )
        if inc < 0:
            self.add_error('progress_increment', 'Progress increment cannot be negative.')
        if not desc:
            self.add_error('work_description', 'Please describe the work completed.')
        if not (cleaned.get('unit') or '').strip() and activity is not None:
            cleaned['unit'] = activity.unit
        if cleaned.get('workforce_count') is None:
            cleaned['workforce_count'] = 0
        return cleaned


class ProjectDocumentForm(forms.ModelForm):
    """Upload supporting site documents and photos scoped to authorized projects."""

    class Meta:
        model = ProjectDocument
        fields = ('project', 'activity', 'progress_log', 'title', 'document_type', 'file', 'notes')
        widgets = {
            'project': forms.Select(attrs={'class': 'form-control', 'id': 'id_doc_project'}),
            'activity': forms.Select(attrs={'class': 'form-control', 'id': 'id_doc_activity'}),
            'progress_log': forms.Select(attrs={'class': 'form-control', 'id': 'id_doc_progress_log'}),
            'title': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'e.g. Weekly Site Report (leave blank to use filename)'}
            ),
            'document_type': forms.Select(attrs={'class': 'form-control'}),
            'file': forms.ClearableFileInput(
                attrs={
                    'id': 'id_doc_file',
                    'class': 'form-control',
                    'accept': '.pdf,.doc,.docx,.xls,.xlsx,.csv,.txt,image/*',
                }
            ),
            'notes': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 3,
                    'placeholder': 'Weekly site report with photos.',
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        allowed_projects = Project.objects.for_user(user)
        self.fields['project'].queryset = allowed_projects
        self.fields['activity'].queryset = get_accessible_activities(user)
        self.fields['progress_log'].queryset = DailyProgressLog.objects.filter(
            project__in=allowed_projects
        ).select_related('project', 'activity')
        self.fields['activity'].required = False
        self.fields['progress_log'].required = False
        self.fields['title'].required = False

    def clean_file(self):
        uploaded = self.cleaned_data.get('file')
        validate_uploaded_document(uploaded)
        return uploaded

    def clean(self):
        cleaned = super().clean()
        project = cleaned.get('project')
        activity = cleaned.get('activity')
        progress_log = cleaned.get('progress_log')
        uploaded = cleaned.get('file')

        if activity and project and activity.project_id != project.id:
            self.add_error('activity', 'Selected activity does not belong to the chosen project.')
        if progress_log and project and progress_log.project_id != project.id:
            self.add_error('progress_log', 'Selected daily progress record does not belong to the chosen project.')
        if not (cleaned.get('title') or '').strip() and uploaded:
            cleaned['title'] = os.path.basename(uploaded.name)
        elif not (cleaned.get('title') or '').strip():
            self.add_error('title', 'Please enter a document title.')
        return cleaned
