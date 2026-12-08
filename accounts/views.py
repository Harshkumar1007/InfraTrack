import logging
import smtplib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User, UserProfile
from projects.models import ActivityHistory, ActivityNotification, Project
from projects.services import get_unread_notification_count, record_activity_history

from .forms import (
    AdminUserCreateForm,
    AdminUserUpdateForm,
    InfraPasswordChangeForm,
    InfraPasswordResetForm,
    InfraSetPasswordForm,
    LoginForm,
    ProfileSettingsForm,
    RegisterForm,
)

logger = logging.getLogger(__name__)


def _safe_role_redirect_url(request, user):
    """Return a validated post-login destination matching the user's role."""
    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        # Prevent redirecting a Site Supervisor straight to the Admin/PM dashboard.
        if user.is_site_supervisor_role and next_url.startswith('/dashboard/'):
            return reverse_lazy(user.get_dashboard_url_name())
        return next_url
    return reverse_lazy(user.get_dashboard_url_name())


def _save_user_form_safely(form):
    """Save a user form atomically, converting duplicate-key IntegrityErrors into form errors."""
    try:
        with transaction.atomic():
            return form.save()
    except IntegrityError as exc:
        err_msg = str(exc).lower()
        if 'email' in err_msg:
            form.add_error('email', 'An account with this email address already exists.')
        elif 'username' in err_msg:
            form.add_error('username', 'This username is already taken. Please choose another.')
        else:
            form.add_error(None, 'An account with these credentials already exists.')
        return None


def root_redirect_view(request):
    """Entry route: send authenticated users to their role dashboard, others to login."""
    if request.user.is_authenticated:
        return redirect(request.user.get_dashboard_url_name())
    return redirect('accounts:login')


def login_view(request):
    """Render and process the InfraTrack Login Page."""
    if request.user.is_authenticated:
        return redirect(request.user.get_dashboard_url_name())

    if request.method == 'POST':
        form = LoginForm(request=request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            if user is None or not user.is_active:
                messages.error(request, 'This account is inactive and cannot log in.')
            else:
                auth_login(request, user)
                if form.cleaned_data.get('remember_me'):
                    request.session.set_expiry(settings.SESSION_COOKIE_AGE)
                else:
                    request.session.set_expiry(0)
                return redirect(_safe_role_redirect_url(request, user))
    else:
        form = LoginForm(request=request)

    return render(
        request,
        'accounts/login.html',
        {
            'form': form,
            'next': request.POST.get('next') or request.GET.get('next', ''),
        },
    )


@login_required
def post_login_redirect_view(request):
    """Route authenticated user based on role."""
    return redirect(request.user.get_dashboard_url_name())


@require_POST
def logout_view(request):
    """End the active login session and return to the login page."""
    auth_logout(request)
    messages.info(request, 'You have been logged out securely.')
    return redirect('accounts:login')


def register_view(request):
    """Register a new InfraTrack account that can subsequently log in."""
    if request.user.is_authenticated:
        return redirect(request.user.get_dashboard_url_name())

    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = _save_user_form_safely(form)
            if user is not None:
                record_activity_history(
                    user,
                    None,
                    'User',
                    user.pk,
                    ActivityHistory.Action.CREATE,
                    f"Registered new account '{user.username}' ({user.get_role_display()}).",
                )
                ActivityNotification.objects.create(
                    actor=user,
                    category=ActivityNotification.Category.SYSTEM,
                    title=f'New user registered: {user.display_name}',
                    message=f'{user.username} registered with role {user.get_role_display()}.',
                )
                messages.success(
                    request,
                    f'Account created for {user.display_name}! Please log in with your credentials.',
                )
                return redirect('accounts:login')
        messages.error(
            request,
            'Please correct the highlighted errors below to complete registration.',
        )
    else:
        form = RegisterForm()

    return render(request, 'accounts/register.html', {'form': form})


class InfraPasswordResetView(PasswordResetView):
    template_name = 'accounts/password_reset_form.html'
    email_template_name = 'accounts/password_reset_email.txt'
    subject_template_name = 'accounts/password_reset_subject.txt'
    form_class = InfraPasswordResetForm
    success_url = reverse_lazy('accounts:password_reset_done')

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(request.user.get_dashboard_url_name())
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            return super().form_valid(form)
        except (OSError, smtplib.SMTPException):
            logger.warning('Password reset email delivery failed due to unconfigured or unreachable mail server.')
            messages.error(
                self.request,
                'Password reset email could not be sent right now because email delivery is unavailable. '
                'Please contact an administrator.',
            )
            return self.render_to_response(self.get_context_data(form=form))

    def form_invalid(self, form):
        messages.error(
            self.request,
            'Please enter a valid email address to receive a password reset link.',
        )
        return super().form_invalid(form)


class InfraPasswordResetDoneView(PasswordResetDoneView):
    template_name = 'accounts/password_reset_done.html'


class InfraPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = 'accounts/password_reset_confirm.html'
    form_class = InfraSetPasswordForm
    success_url = reverse_lazy('accounts:login')

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            'Your password has been reset successfully. Please log in with your new password.',
        )
        return response

    def form_valid(self, form):
        try:
            return super().form_valid(form)
        except (OSError, smtplib.SMTPException):
            logger.warning('Password reset email delivery failed due to unconfigured or unreachable mail server.')
            messages.error(
                self.request,
                'Password reset email could not be sent right now because email delivery is unavailable. '
                'Please contact an administrator.',
            )
            return self.render_to_response(self.get_context_data(form=form))

    def form_invalid(self, form):
        messages.error(
            self.request,
            'Could not reset your password. Please fix the highlighted errors below.',
        )
        return super().form_invalid(form)


class InfraPasswordResetCompleteView(PasswordResetCompleteView):
    template_name = 'accounts/password_reset_complete.html'


@login_required
def settings_view(request):
    """Protected workspace settings, profile editor, and password change view."""
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)
    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    initial_profile = {
        'full_name': request.user.display_name,
        'email': request.user.email,
        'phone': request.user.phone,
        'department': request.user.department,
        'employee_id': profile.employee_id,
        'organization': profile.organization,
        'designation': profile.designation,
        'bio': profile.bio,
    }
    form = ProfileSettingsForm(user=request.user, initial=initial_profile)
    password_form = InfraPasswordChangeForm(user=request.user)

    if request.method == 'POST':
        action = (request.POST.get('action') or 'update_profile').strip()
        if action == 'change_password':
            password_form = InfraPasswordChangeForm(user=request.user, data=request.POST)
            if password_form.is_valid():
                updated_user = password_form.save()
                update_session_auth_hash(request, updated_user)
                record_activity_history(
                    updated_user,
                    None,
                    'User',
                    updated_user.pk,
                    ActivityHistory.Action.UPDATE,
                    f"Changed account password for '{updated_user.username}'.",
                )
                messages.success(request, 'Password updated successfully. Your session remains active.')
                return redirect('accounts:settings')
            messages.error(request, 'Please fix the highlighted password errors below.')
        else:
            form = ProfileSettingsForm(request.POST, user=request.user)
            if form.is_valid():
                with transaction.atomic():
                    form.save(request.user)
                    record_activity_history(
                        request.user,
                        None,
                        'UserProfile',
                        profile.pk,
                        ActivityHistory.Action.UPDATE,
                        f"Updated profile settings for '{request.user.username}'.",
                    )
                messages.success(request, 'Profile settings updated successfully.')
                return redirect('accounts:settings')
            messages.error(request, 'Please fix the highlighted errors below.')

    return render(
        request,
        'accounts/settings.html',
        {
            'page_title': 'Settings',
            'active_nav': 'settings',
            'form': form,
            'password_form': password_form,
            'profile': profile,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN)
def user_management_view(request):
    """Admin-only user directory with search, role/status filtering, and pagination."""
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    search_query = (request.GET.get('q') or '').strip()
    role_filter = (request.GET.get('role') or '').strip()
    status_filter = (request.GET.get('status') or '').strip()

    users_qs = User.objects.all().order_by('-date_joined', 'username')
    if search_query:
        users_qs = users_qs.filter(
            Q(first_name__icontains=search_query)
            | Q(last_name__icontains=search_query)
            | Q(username__icontains=search_query)
            | Q(email__icontains=search_query)
        )
    if role_filter in dict(User.Role.choices):
        users_qs = users_qs.filter(role=role_filter)
    if status_filter == 'active':
        users_qs = users_qs.filter(is_active=True)
    elif status_filter == 'inactive':
        users_qs = users_qs.filter(is_active=False)

    paginator = Paginator(users_qs, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    preserved = request.GET.copy()
    preserved.pop('page', None)

    return render(
        request,
        'accounts/user_management.html',
        {
            'page_title': 'User Management',
            'active_nav': 'users',
            'page_obj': page_obj,
            'users': page_obj.object_list,
            'search_query': search_query,
            'role_filter': role_filter,
            'status_filter': status_filter,
            'role_choices': User.Role.choices,
            'query_string': preserved.urlencode(),
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN)
def user_create_view(request):
    """Admin-only endpoint to create a new InfraTrack user with assigned role."""
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        form = AdminUserCreateForm(request.POST)
        if form.is_valid():
            new_user = _save_user_form_safely(form)
            if new_user is not None:
                record_activity_history(
                    request.user,
                    None,
                    'User',
                    new_user.pk,
                    ActivityHistory.Action.CREATE,
                    f"Administrator created user '{new_user.username}' ({new_user.get_role_display()}).",
                )
                ActivityNotification.objects.create(
                    actor=request.user,
                    recipient=new_user,
                    category=ActivityNotification.Category.SYSTEM,
                    title=f"Account created with role '{new_user.get_role_display()}'",
                    message=f'Your InfraTrack account ({new_user.username}) was created by {request.user.display_name}.',
                )
                messages.success(
                    request,
                    f"User '{new_user.display_name}' ({new_user.get_role_display()}) created successfully.",
                )
                return redirect('accounts:user_management')
        messages.error(request, 'Please fix the highlighted errors below.')
    else:
        form = AdminUserCreateForm()

    return render(
        request,
        'accounts/user_form.html',
        {
            'page_title': 'Add User',
            'active_nav': 'users',
            'form': form,
            'is_edit': False,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN)
def user_detail_view(request, pk):
    """Admin-only view displaying a user's profile, role, and project assignments."""
    target_user = get_object_or_404(User, pk=pk)
    target_profile, _ = UserProfile.objects.get_or_create(user=target_user)
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    managed_projects = Project.objects.filter(manager=target_user)
    supervised_projects = Project.objects.filter(supervisors=target_user)

    return render(
        request,
        'accounts/user_detail.html',
        {
            'page_title': target_user.display_name,
            'active_nav': 'users',
            'target_user': target_user,
            'target_profile': target_profile,
            'managed_projects': managed_projects,
            'supervised_projects': supervised_projects,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN)
def user_edit_view(request, pk):
    """Admin-only endpoint to edit user details, role, and active status."""
    target_user = get_object_or_404(User, pk=pk)
    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    previous_role = target_user.role
    previous_active = target_user.is_active

    if request.method == 'POST':
        form = AdminUserUpdateForm(request.POST, instance=target_user, acting_user=request.user)
        if form.is_valid():
            updated_user = _save_user_form_safely(form)
            if updated_user is not None:
                changes = []
                if updated_user.role != previous_role:
                    changes.append(f"role updated to {updated_user.get_role_display()}")
                if updated_user.is_active != previous_active:
                    changes.append('account activated' if updated_user.is_active else 'account deactivated')

                if changes:
                    record_activity_history(
                        request.user,
                        None,
                        'User',
                        updated_user.pk,
                        ActivityHistory.Action.UPDATE,
                        f"Updated user '{updated_user.username}': {', '.join(changes)}.",
                    )
                    ActivityNotification.objects.create(
                        actor=request.user,
                        recipient=updated_user,
                        category=ActivityNotification.Category.SYSTEM,
                        title=f"Account updated for {updated_user.display_name}",
                        message=f"Administrator {request.user.display_name}: {', '.join(changes)}.",
                    )
                else:
                    record_activity_history(
                        request.user,
                        None,
                        'User',
                        updated_user.pk,
                        ActivityHistory.Action.UPDATE,
                        f"Updated profile details for user '{updated_user.username}'.",
                    )
                messages.success(request, f"User '{updated_user.display_name}' updated successfully.")
                return redirect('accounts:user_management')
        messages.error(request, 'Please fix the highlighted errors below.')
    else:
        form = AdminUserUpdateForm(instance=target_user, acting_user=request.user)

    return render(
        request,
        'accounts/user_form.html',
        {
            'page_title': f'Edit {target_user.display_name}',
            'active_nav': 'users',
            'form': form,
            'target_user': target_user,
            'is_edit': True,
            'unread_notification_count': unread_count,
        },
    )


@login_required
@role_required(User.Role.ADMIN)
def user_toggle_active_view(request, pk):
    """Safely activate or deactivate a user account after explicit POST confirmation."""
    target_user = get_object_or_404(User, pk=pk)
    if target_user.pk == request.user.pk:
        messages.error(request, 'You cannot deactivate your own administrator account.')
        return redirect('accounts:user_management')

    accessible = Project.objects.for_user(request.user)
    unread_count = get_unread_notification_count(request.user, accessible)

    if request.method == 'POST':
        target_user.is_active = not target_user.is_active
        target_user.save(update_fields=['is_active'])
        action_word = 'activated' if target_user.is_active else 'deactivated'
        record_activity_history(
            request.user,
            None,
            'User',
            target_user.pk,
            ActivityHistory.Action.UPDATE,
            f"User account '{target_user.username}' {action_word}.",
        )
        ActivityNotification.objects.create(
            actor=request.user,
            recipient=target_user,
            category=ActivityNotification.Category.SYSTEM,
            title=f"User account '{target_user.username}' {action_word}",
            message=f"Account status changed to {'Active' if target_user.is_active else 'Inactive'} by {request.user.display_name}.",
        )
        messages.success(request, f"User '{target_user.display_name}' has been {action_word}.")
        return redirect('accounts:user_management')

    return render(
        request,
        'accounts/user_confirm_toggle.html',
        {
            'page_title': f'Confirm Status Change | {target_user.display_name}',
            'active_nav': 'users',
            'target_user': target_user,
            'unread_notification_count': unread_count,
        },
    )
