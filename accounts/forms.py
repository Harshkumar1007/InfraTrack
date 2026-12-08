import re

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm, UserCreationForm
from django.core.exceptions import ValidationError
from django.db.models import Q

User = get_user_model()

PHONE_PATTERN = re.compile(r'^\+?[0-9\s\-().]+$')


def _validate_phone_number(raw_value):
    """Validate optional international phone numbers while preserving standard formatting."""
    phone = (raw_value or '').strip()
    if not phone:
        return ''
    if not PHONE_PATTERN.match(phone):
        raise ValidationError('Enter a valid phone number (digits, +, spaces, hyphens, parentheses, or dots).')
    digit_count = sum(ch.isdigit() for ch in phone)
    if digit_count < 7 or digit_count > 15:
        raise ValidationError('Phone number must contain between 7 and 15 digits.')
    return phone


class LoginForm(forms.Form):
    """Authenticate an InfraTrack user via email address or username."""

    identifier = forms.CharField(
        label='Email Address or Username',
        max_length=254,
        widget=forms.TextInput(
            attrs={
                'id': 'id_identifier',
                'class': 'auth-input',
                'placeholder': 'Email Address or Username',
                'autocomplete': 'username',
                'autofocus': True,
            }
        ),
    )
    password = forms.CharField(
        label='Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'id': 'id_password',
                'class': 'auth-input auth-input--password',
                'placeholder': 'Password',
                'autocomplete': 'current-password',
            }
        ),
    )
    remember_me = forms.BooleanField(
        label='Remember me',
        required=False,
        widget=forms.CheckboxInput(
            attrs={
                'id': 'id_remember_me',
                'class': 'remember-checkbox',
            }
        ),
    )

    error_messages = {
        'invalid_login': 'Invalid email/username or password. Please check your credentials and try again.',
        'inactive': 'This account is inactive. Please contact an administrator to restore access.',
    }

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        identifier = (cleaned_data.get('identifier') or '').strip()
        password = cleaned_data.get('password')

        if identifier and password:
            self.user_cache = authenticate(
                self.request,
                username=identifier,
                password=password,
            )
            if self.user_cache is None:
                matched_user = (
                    User.objects.filter(
                        Q(email__iexact=identifier) | Q(username__iexact=identifier)
                    )
                    .order_by('id')
                    .first()
                )
                if (
                    matched_user is not None
                    and matched_user.check_password(password)
                    and not matched_user.is_active
                ):
                    raise ValidationError(
                        self.error_messages['inactive'],
                        code='inactive',
                    )
                raise ValidationError(
                    self.error_messages['invalid_login'],
                    code='invalid_login',
                )
            if not self.user_cache.is_active:
                raise ValidationError(
                    self.error_messages['inactive'],
                    code='inactive',
                )

        return cleaned_data

    def get_user(self):
        return self.user_cache


class RegisterForm(UserCreationForm):
    """Create a standard InfraTrack account with strict server-side validation."""

    ALLOWED_PUBLIC_ROLES = {
        User.Role.SITE_SUPERVISOR,
        User.Role.PROJECT_MANAGER,
    }
    PUBLIC_ROLE_CHOICES = [
        (User.Role.SITE_SUPERVISOR, 'Site Supervisor'),
        (User.Role.PROJECT_MANAGER, 'Project Manager'),
    ]

    full_name = forms.CharField(
        label='Full Name',
        max_length=150,
        widget=forms.TextInput(
            attrs={
                'id': 'id_full_name',
                'class': 'auth-input',
                'placeholder': 'Full Name',
                'autocomplete': 'name',
                'autofocus': True,
            }
        ),
    )
    username = forms.CharField(
        label='Username',
        max_length=150,
        widget=forms.TextInput(
            attrs={
                'id': 'id_username',
                'class': 'auth-input',
                'placeholder': 'Username',
                'autocomplete': 'username',
            }
        ),
    )
    email = forms.EmailField(
        label='Email Address',
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                'id': 'id_email',
                'class': 'auth-input',
                'placeholder': 'Email Address',
                'autocomplete': 'email',
            }
        ),
    )
    role = forms.ChoiceField(
        label='Role',
        choices=PUBLIC_ROLE_CHOICES,
        initial=User.Role.SITE_SUPERVISOR,
        widget=forms.Select(
            attrs={
                'id': 'id_role',
                'class': 'auth-input auth-select-icon',
            }
        ),
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('full_name', 'username', 'email', 'role')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].widget.attrs.update(
            {
                'id': 'id_password1',
                'class': 'auth-input auth-input--password',
                'placeholder': 'Password',
                'autocomplete': 'new-password',
            }
        )
        self.fields['password2'].widget.attrs.update(
            {
                'id': 'id_password2',
                'class': 'auth-input auth-input--password',
                'placeholder': 'Confirm Password',
                'autocomplete': 'new-password',
            }
        )

    def clean_full_name(self):
        full_name = ' '.join((self.cleaned_data.get('full_name') or '').split())
        if len(full_name) < 2:
            raise ValidationError('Please enter your full name (at least 2 characters).')
        return full_name

    def clean_username(self):
        username = (self.cleaned_data.get('username') or '').strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError('This username is already taken. Please choose another.')
        return username

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('An account with this email address already exists.')
        return email

    def clean_phone(self):
        return _validate_phone_number(self.cleaned_data.get('phone'))

    def clean_role(self):
        role = self.cleaned_data.get('role')
        if role not in self.ALLOWED_PUBLIC_ROLES:
            raise ValidationError(
                'Invalid role selection. Public registration only permits Project Manager or Site Supervisor.'
            )
        return role

    def save(self, commit=True):
        user = super().save(commit=False)
        name_parts = self.cleaned_data['full_name'].split(None, 1)
        user.first_name = name_parts[0]
        user.last_name = name_parts[1] if len(name_parts) > 1 else ''
        user.username = self.cleaned_data['username']
        user.email = self.cleaned_data['email']

        role = self.cleaned_data['role']
        if role not in self.ALLOWED_PUBLIC_ROLES:
            role = User.Role.SITE_SUPERVISOR
        user.role = role
        user.is_staff = False
        user.is_superuser = False
        user.is_active = True

        if commit:
            user.save()
        return user


class InfraPasswordResetForm(PasswordResetForm):
    email = forms.EmailField(
        label='Email Address',
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                'id': 'id_email',
                'class': 'auth-input',
                'placeholder': 'Email Address',
                'autocomplete': 'email',
                'autofocus': True,
            }
        ),
    )


class InfraSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['new_password1'].widget.attrs.update(
            {
                'id': 'id_new_password1',
                'class': 'auth-input auth-input--password',
                'placeholder': 'New Password',
                'autocomplete': 'new-password',
                'autofocus': True,
            }
        )
        self.fields['new_password2'].widget.attrs.update(
            {
                'id': 'id_new_password2',
                'class': 'auth-input auth-input--password',
                'placeholder': 'Confirm New Password',
                'autocomplete': 'new-password',
            }
        )


class AdminUserCreateForm(UserCreationForm):
    """Admin-only form to create InfraTrack users with explicit role assignment and hashed password."""

    full_name = forms.CharField(
        label='Full Name',
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Harsh Kumar'}),
    )
    email = forms.EmailField(
        label='Email Address',
        max_length=254,
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'e.g. user@infratrack.local'}),
    )
    role = forms.ChoiceField(
        label='Role',
        choices=User.Role.choices,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    phone = forms.CharField(
        label='Phone',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Optional contact number'}),
    )
    department = forms.CharField(
        label='Department',
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Civil Engineering'}),
    )
    employee_id = forms.CharField(
        label='Employee ID',
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. EMP-101'}),
    )
    organization = forms.CharField(
        label='Organization',
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. InfraTrack Corp'}),
    )
    designation = forms.CharField(
        label='Designation',
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Site Engineer'}),
    )
    is_active = forms.BooleanField(
        label='Active Account',
        required=False,
        initial=True,
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('full_name', 'username', 'email', 'role', 'phone', 'department', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update(
            {'class': 'form-control', 'placeholder': 'Username'}
        )
        self.fields['password1'].widget.attrs.update(
            {'class': 'form-control', 'placeholder': 'Password'}
        )
        self.fields['password2'].widget.attrs.update(
            {'class': 'form-control', 'placeholder': 'Confirm Password'}
        )

    def clean_full_name(self):
        name = ' '.join((self.cleaned_data.get('full_name') or '').split())
        if len(name) < 2:
            raise ValidationError('Full name must be at least 2 characters.')
        return name

    def clean_username(self):
        username = (self.cleaned_data.get('username') or '').strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError('This username is already taken.')
        return username

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('An account with this email address already exists.')
        return email

    def clean_phone(self):
        return _validate_phone_number(self.cleaned_data.get('phone'))

    def save(self, commit=True):
        user = super().save(commit=False)
        parts = self.cleaned_data['full_name'].split(None, 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ''
        user.email = self.cleaned_data['email']
        user.role = self.cleaned_data['role']
        user.phone = self.cleaned_data.get('phone', '')
        user.department = self.cleaned_data.get('department', '')
        user.is_active = bool(self.cleaned_data.get('is_active'))
        user.is_staff = user.role == User.Role.ADMIN
        if commit:
            user.save()
            from accounts.models import UserProfile

            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.employee_id = (self.cleaned_data.get('employee_id') or '').strip()
            profile.organization = (self.cleaned_data.get('organization') or '').strip()
            profile.designation = (self.cleaned_data.get('designation') or '').strip()
            profile.save()
        return user


class AdminUserUpdateForm(forms.ModelForm):
    """Admin-only form to edit user details, assign roles, and toggle activation safely."""

    full_name = forms.CharField(
        label='Full Name',
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    employee_id = forms.CharField(
        label='Employee ID',
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    organization = forms.CharField(
        label='Organization',
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    designation = forms.CharField(
        label='Designation',
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    class Meta:
        model = User
        fields = ('full_name', 'username', 'email', 'role', 'phone', 'department', 'is_active')
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'role': forms.Select(attrs={'class': 'form-control'}),
            'phone': forms.TextInput(attrs={'class': 'form-control'}),
            'department': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        if self.instance and self.instance.pk:
            self.fields['full_name'].initial = self.instance.display_name
            profile = getattr(self.instance, 'profile', None)
            if profile:
                self.fields['employee_id'].initial = profile.employee_id
                self.fields['organization'].initial = profile.organization
                self.fields['designation'].initial = profile.designation

    def clean_full_name(self):
        name = ' '.join((self.cleaned_data.get('full_name') or '').split())
        if len(name) < 2:
            raise ValidationError('Full name must be at least 2 characters.')
        return name

    def clean_username(self):
        username = (self.cleaned_data.get('username') or '').strip()
        qs = User.objects.filter(username__iexact=username)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('This username is already taken.')
        return username

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('Another account with this email address already exists.')
        return email

    def clean_phone(self):
        return _validate_phone_number(self.cleaned_data.get('phone'))

    def clean(self):
        cleaned = super().clean()
        if self.acting_user and self.instance and self.acting_user.pk == self.instance.pk:
            if not cleaned.get('is_active', True):
                self.add_error('is_active', 'You cannot deactivate your own administrator account.')
            if cleaned.get('role') != self.instance.role:
                self.add_error('role', 'You cannot change your own role from User Management.')
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        parts = self.cleaned_data['full_name'].split(None, 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ''
        user.email = self.cleaned_data['email']
        if not user.is_superuser:
            user.is_staff = user.role == User.Role.ADMIN
        if commit:
            user.save()
            from accounts.models import UserProfile

            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.employee_id = (self.cleaned_data.get('employee_id') or '').strip()
            profile.organization = (self.cleaned_data.get('organization') or '').strip()
            profile.designation = (self.cleaned_data.get('designation') or '').strip()
            profile.save()
        return user


class ProfileSettingsForm(forms.Form):
    """Self-service profile editor that never permits role or privilege escalation."""

    full_name = forms.CharField(
        label='Full Name',
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    email = forms.EmailField(
        label='Email Address',
        max_length=254,
        required=True,
        error_messages={
            'required': 'Email address is required.',
            'invalid': 'Enter a valid email address.',
        },
        widget=forms.EmailInput(attrs={'class': 'form-control'}),
    )
    phone = forms.CharField(
        label='Phone',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Contact number'}),
    )
    department = forms.CharField(
        label='Department',
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Civil Engineering'}),
    )
    employee_id = forms.CharField(
        label='Employee ID',
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. EMP-104'}),
    )
    organization = forms.CharField(
        label='Organization',
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Organization name'}),
    )
    designation = forms.CharField(
        label='Designation',
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Senior Site Engineer'}),
    )
    bio = forms.CharField(
        label='Bio / Notes',
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Brief bio'}),
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_full_name(self):
        name = ' '.join((self.cleaned_data.get('full_name') or '').split())
        if len(name) < 2:
            raise ValidationError('Full name must be at least 2 characters.')
        return name

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not email:
            raise ValidationError('Email address is required.')
        qs = User.objects.filter(email__iexact=email)
        if self.user and self.user.pk:
            qs = qs.exclude(pk=self.user.pk)
        if qs.exists():
            raise ValidationError('Another account with this email address already exists.')
        return email

    def clean_phone(self):
        return _validate_phone_number(self.cleaned_data.get('phone'))

    def save(self, user):
        parts = self.cleaned_data['full_name'].split(None, 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ''
        user.email = self.cleaned_data['email']
        user.phone = (self.cleaned_data.get('phone') or '').strip()
        user.department = (self.cleaned_data.get('department') or '').strip()
        user.save(update_fields=['first_name', 'last_name', 'email', 'phone', 'department'])

        from accounts.models import UserProfile

        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.employee_id = (self.cleaned_data.get('employee_id') or '').strip()
        profile.organization = (self.cleaned_data.get('organization') or '').strip()
        profile.designation = (self.cleaned_data.get('designation') or '').strip()
        profile.bio = (self.cleaned_data.get('bio') or '').strip()
        profile.save()


class InfraPasswordChangeForm(PasswordChangeForm):
    """Authenticated user password change form matching InfraTrack form styling."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, placeholder in (
            ('old_password', 'Enter your current password'),
            ('new_password1', 'Enter a strong new password'),
            ('new_password2', 'Confirm your new password'),
        ):
            self.fields[field_name].widget.attrs.update(
                {
                    'class': 'form-control',
                    'placeholder': placeholder,
                }
            )
