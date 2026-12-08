import re
import smtplib
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserProfile
from projects.models import ActivityHistory, Project, ProjectAssignment

User = get_user_model()


class AuthenticationFlowTests(TestCase):
    def setUp(self):
        self.password = 'InfraStrong!2026'
        self.admin_user = User.objects.create_user(
            username='admin_lead',
            email='admin@infratrack.local',
            password=self.password,
            first_name='Aarav',
            last_name='Admin',
            role=User.Role.ADMIN,
        )
        self.pm_user = User.objects.create_user(
            username='pm_lead',
            email='pm@infratrack.local',
            password=self.password,
            first_name='Priya',
            last_name='Manager',
            role=User.Role.PROJECT_MANAGER,
        )
        self.supervisor_user = User.objects.create_user(
            username='site_sup',
            email='supervisor@infratrack.local',
            password=self.password,
            first_name='Sam',
            last_name='Supervisor',
            role=User.Role.SITE_SUPERVISOR,
        )
        self.inactive_user = User.objects.create_user(
            username='inactive_user',
            email='inactive@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
            is_active=False,
        )

    def test_login_page_renders_required_controls(self):
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Welcome Back!')
        self.assertContains(response, 'name="identifier"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'data-password-toggle="id_password"')
        self.assertContains(response, 'name="remember_me"')
        self.assertContains(response, reverse('accounts:password_reset'))
        self.assertContains(response, reverse('accounts:register'))
        self.assertContains(response, 'type="submit"')

    def test_internal_pages_protected_from_unauthenticated_access(self):
        for url_name in ('dashboard:main_dashboard', 'dashboard:supervisor_dashboard'):
            target = reverse(url_name)
            response = self.client.get(target)
            self.assertRedirects(
                response,
                f"{reverse('accounts:login')}?next={target}",
                fetch_redirect_response=False,
            )

    def test_login_with_email_and_username_case_insensitive(self):
        response = self.client.post(
            reverse('accounts:login'),
            {'identifier': 'PM@InfraTrack.local', 'password': self.password},
        )
        self.assertRedirects(response, reverse('dashboard:main_dashboard'))

        self.client.post(reverse('accounts:logout'))

        response = self.client.post(
            reverse('accounts:login'),
            {'identifier': 'SITE_SUP', 'password': self.password},
        )
        self.assertRedirects(response, reverse('dashboard:supervisor_dashboard'))

    def test_role_based_redirects(self):
        self.client.post(
            reverse('accounts:login'),
            {'identifier': self.admin_user.email, 'password': self.password},
        )
        self.assertEqual(
            self.client.get(reverse('dashboard:main_dashboard')).status_code, 200
        )
        self.client.post(reverse('accounts:logout'))

        resp_pm = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.pm_user.email, 'password': self.password},
        )
        self.assertRedirects(resp_pm, reverse('dashboard:main_dashboard'))
        self.client.post(reverse('accounts:logout'))

        resp_sup = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.supervisor_user.email, 'password': self.password},
        )
        self.assertRedirects(resp_sup, reverse('dashboard:supervisor_dashboard'))

    def test_site_supervisor_cannot_access_main_dashboard(self):
        self.client.force_login(self.supervisor_user)
        response = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertRedirects(response, reverse('dashboard:supervisor_dashboard'))

    def test_invalid_credentials_show_error_message(self):
        response = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.pm_user.email, 'password': 'WrongPassword123!'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid email/username or password')
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_inactive_user_cannot_log_in(self):
        response = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.inactive_user.email, 'password': self.password},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'inactive')
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_remember_me_controls_session_expiry(self):
        self.client.post(
            reverse('accounts:login'),
            {
                'identifier': self.pm_user.email,
                'password': self.password,
                'remember_me': 'on',
            },
        )
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.assertEqual(
            self.client.session.get_expiry_age(), settings.SESSION_COOKIE_AGE
        )
        self.client.post(reverse('accounts:logout'))

        self.client.post(
            reverse('accounts:login'),
            {
                'identifier': self.pm_user.email,
                'password': self.password,
            },
        )
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_registration_creates_account_that_can_log_in(self):
        response = self.client.post(
            reverse('accounts:register'),
            {
                'full_name': 'Riya Engineer',
                'username': 'riya_sup',
                'email': 'riya@infratrack.local',
                'role': User.Role.SITE_SUPERVISOR,
                'password1': 'SiteStrong!2026',
                'password2': 'SiteStrong!2026',
            },
        )
        self.assertRedirects(response, reverse('accounts:login'))

        login_resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': 'riya@infratrack.local', 'password': 'SiteStrong!2026'},
        )
        self.assertRedirects(login_resp, reverse('dashboard:supervisor_dashboard'))

    def test_registration_rejects_admin_role_escalation(self):
        response = self.client.post(
            reverse('accounts:register'),
            {
                'full_name': 'Sneaky User',
                'username': 'sneaky_admin',
                'email': 'sneaky@infratrack.local',
                'role': User.Role.ADMIN,
                'password1': 'SiteStrong!2026',
                'password2': 'SiteStrong!2026',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='sneaky_admin').exists())

    def test_registration_rejects_duplicate_username_email_and_weak_password(self):
        # Duplicate username (case-insensitive)
        dup_user = self.client.post(
            reverse('accounts:register'),
            {
                'full_name': 'Dup Username',
                'username': 'PM_LEAD',
                'email': 'unique_new@infratrack.local',
                'role': User.Role.PROJECT_MANAGER,
                'password1': 'SiteStrong!2026',
                'password2': 'SiteStrong!2026',
            },
        )
        self.assertEqual(dup_user.status_code, 200)
        self.assertContains(dup_user, 'username is already taken')

        # Duplicate email (case-insensitive)
        dup_email = self.client.post(
            reverse('accounts:register'),
            {
                'full_name': 'Dup Email',
                'username': 'unique_user_99',
                'email': 'PM@InfraTrack.local',
                'role': User.Role.PROJECT_MANAGER,
                'password1': 'SiteStrong!2026',
                'password2': 'SiteStrong!2026',
            },
        )
        self.assertEqual(dup_email.status_code, 200)
        self.assertContains(dup_email, 'email address already exists')

        # Weak password and mismatched confirmation
        weak_pw = self.client.post(
            reverse('accounts:register'),
            {
                'full_name': 'Weak Password',
                'username': 'weak_user_1',
                'email': 'weak@infratrack.local',
                'role': User.Role.SITE_SUPERVISOR,
                'password1': '12345',
                'password2': '123456',
            },
        )
        self.assertEqual(weak_pw.status_code, 200)
        self.assertFalse(User.objects.filter(username='weak_user_1').exists())

    def test_registration_hashes_password_and_assigns_pm_role_securely(self):
        response = self.client.post(
            reverse('accounts:register'),
            {
                'full_name': 'Karan Project Lead',
                'username': 'karan_pm',
                'email': 'karan@infratrack.local',
                'role': User.Role.PROJECT_MANAGER,
                'password1': 'InfraPM!2026',
                'password2': 'InfraPM!2026',
            },
        )
        self.assertRedirects(response, reverse('accounts:login'))
        created = User.objects.get(username='karan_pm')
        self.assertEqual(created.role, User.Role.PROJECT_MANAGER)
        self.assertFalse(created.is_staff)
        self.assertFalse(created.is_superuser)
        self.assertNotEqual(created.password, 'InfraPM!2026')
        self.assertTrue(created.check_password('InfraPM!2026'))

        login_resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': 'karan_pm', 'password': 'InfraPM!2026'},
        )
        self.assertRedirects(login_resp, reverse('dashboard:main_dashboard'))

    def test_forgot_password_recovery_flow(self):
        response = self.client.post(
            reverse('accounts:password_reset'),
            {'email': self.pm_user.email},
        )
        self.assertRedirects(response, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)

        match = re.search(r'(/reset/[^\s]+)', mail.outbox[0].body)
        self.assertIsNotNone(match)
        reset_path = match.group(1)

        confirm_get = self.client.get(reset_path, follow=True)
        self.assertEqual(confirm_get.status_code, 200)

        # Follow redirect to set-password URL and submit new password
        set_url = confirm_get.request['PATH_INFO']
        confirm_post = self.client.post(
            set_url,
            {
                'new_password1': 'NewInfraPass!2026',
                'new_password2': 'NewInfraPass!2026',
            },
        )
        self.assertRedirects(confirm_post, reverse('accounts:login'))

        # Reusing the same one-time reset token must fail validation.
        reused_get = self.client.get(reset_path, follow=True)
        self.assertEqual(reused_get.status_code, 200)
        self.assertContains(reused_get, 'Invalid Reset Link')

        login_resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.pm_user.email, 'password': 'NewInfraPass!2026'},
        )
        self.assertRedirects(login_resp, reverse('dashboard:main_dashboard'))

    def test_forgot_password_invalid_email_and_invalid_token_errors(self):
        invalid_email_resp = self.client.post(
            reverse('accounts:password_reset'),
            {'email': 'not-an-email'},
        )
        self.assertEqual(invalid_email_resp.status_code, 200)
        self.assertContains(invalid_email_resp, 'valid email address')

        bad_token_resp = self.client.get(
            reverse(
                'accounts:password_reset_confirm',
                kwargs={'uidb64': 'MQ', 'token': 'invalid-token-123'},
            )
        )
        self.assertEqual(bad_token_resp.status_code, 200)
        self.assertContains(bad_token_resp, 'Invalid Reset Link')

    def test_logout_terminates_session(self):
        self.client.force_login(self.pm_user)
        logout_resp = self.client.post(reverse('accounts:logout'))
        self.assertRedirects(logout_resp, reverse('accounts:login'))

        protected_resp = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertRedirects(
            protected_resp,
            f"{reverse('accounts:login')}?next={reverse('dashboard:main_dashboard')}",
            fetch_redirect_response=False,
        )


class UserManagementTests(TestCase):
    def setUp(self):
        self.password = 'InfraUserMgmt!2026'
        self.admin = User.objects.create_user(
            username='um_admin',
            email='um_admin@infratrack.local',
            password=self.password,
            first_name='Admin',
            last_name='Lead',
            role=User.Role.ADMIN,
        )
        self.pm = User.objects.create_user(
            username='um_pm',
            email='um_pm@infratrack.local',
            password=self.password,
            first_name='Manager',
            last_name='One',
            role=User.Role.PROJECT_MANAGER,
        )
        self.supervisor = User.objects.create_user(
            username='um_sup',
            email='um_sup@infratrack.local',
            password=self.password,
            first_name='Supervisor',
            last_name='One',
            role=User.Role.SITE_SUPERVISOR,
        )

    def test_non_admin_users_blocked_from_user_management(self):
        protected = [
            reverse('accounts:user_management'),
            reverse('accounts:user_create'),
            reverse('accounts:user_detail', kwargs={'pk': self.supervisor.pk}),
            reverse('accounts:user_edit', kwargs={'pk': self.supervisor.pk}),
            reverse('accounts:user_toggle_active', kwargs={'pk': self.supervisor.pk}),
        ]

        # Project Manager is redirected to Main Dashboard
        self.client.force_login(self.pm)
        for url in protected:
            resp = self.client.get(url)
            self.assertRedirects(resp, reverse('dashboard:main_dashboard'))

        # Site Supervisor is redirected to Supervisor Dashboard
        self.client.force_login(self.supervisor)
        for url in protected:
            resp = self.client.get(url)
            self.assertRedirects(resp, reverse('dashboard:supervisor_dashboard'))

    def test_admin_search_filter_create_edit_role_and_deactivate(self):
        self.client.force_login(self.admin)

        # List, search & role filter
        list_resp = self.client.get(reverse('accounts:user_management'))
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, 'um_pm@infratrack.local')
        self.assertContains(list_resp, 'um_sup@infratrack.local')

        role_resp = self.client.get(
            reverse('accounts:user_management'),
            {'role': User.Role.SITE_SUPERVISOR, 'q': 'um_sup'},
        )
        self.assertContains(role_resp, 'um_sup@infratrack.local')
        self.assertNotContains(role_resp, 'um_pm@infratrack.local')

        # Admin creates a new Project Manager account with hashed password
        create_resp = self.client.post(
            reverse('accounts:user_create'),
            {
                'full_name': 'Nisha Engineer',
                'username': 'nisha_pm',
                'email': 'nisha@infratrack.local',
                'role': User.Role.PROJECT_MANAGER,
                'phone': '9999988888',
                'department': 'Structures',
                'is_active': 'on',
                'password1': 'NishaStrong!2026',
                'password2': 'NishaStrong!2026',
            },
        )
        self.assertRedirects(create_resp, reverse('accounts:user_management'))
        created = User.objects.get(username='nisha_pm')
        self.assertEqual(created.role, User.Role.PROJECT_MANAGER)
        self.assertNotEqual(created.password, 'NishaStrong!2026')
        self.assertTrue(created.check_password('NishaStrong!2026'))

        # Admin edits user & assigns new role
        edit_resp = self.client.post(
            reverse('accounts:user_edit', kwargs={'pk': created.pk}),
            {
                'full_name': 'Nisha Lead',
                'username': 'nisha_pm',
                'email': 'nisha@infratrack.local',
                'role': User.Role.SITE_SUPERVISOR,
                'phone': '9999988888',
                'department': 'Field Ops',
                'is_active': 'on',
            },
        )
        self.assertRedirects(edit_resp, reverse('accounts:user_management'))
        created.refresh_from_db()
        self.assertEqual(created.role, User.Role.SITE_SUPERVISOR)

        # GET on toggle-active does NOT deactivate; POST deactivates cleanly
        toggle_url = reverse('accounts:user_toggle_active', kwargs={'pk': created.pk})
        self.assertEqual(self.client.get(toggle_url).status_code, 200)
        created.refresh_from_db()
        self.assertTrue(created.is_active)

        self.client.post(toggle_url)
        created.refresh_from_db()
        self.assertFalse(created.is_active)

        # Deactivated user can no longer log in
        self.client.logout()
        login_resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': 'nisha@infratrack.local', 'password': 'NishaStrong!2026'},
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertContains(login_resp, 'inactive')

    def test_admin_cannot_self_deactivate_or_self_demote(self):
        self.client.force_login(self.admin)

        self_edit = self.client.post(
            reverse('accounts:user_edit', kwargs={'pk': self.admin.pk}),
            {
                'full_name': 'Admin Lead',
                'username': 'um_admin',
                'email': 'um_admin@infratrack.local',
                'role': User.Role.SITE_SUPERVISOR,
                'is_active': '',
            },
        )
        self.assertEqual(self_edit.status_code, 200)
        self.assertContains(self_edit, 'cannot deactivate your own')
        self.assertContains(self_edit, 'cannot change your own role')
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, User.Role.ADMIN)


class ProfileAndAccountExtendedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = 'InfraAccExt!2026'
        cls.admin = User.objects.create_user(
            username='ext_admin',
            email='ext_admin@infratrack.local',
            password=cls.password,
            first_name='Ext',
            last_name='Admin',
            role=User.Role.ADMIN,
        )
        cls.pm = User.objects.create_user(
            username='ext_pm',
            email='ext_pm@infratrack.local',
            password=cls.password,
            first_name='Ext',
            last_name='PM',
            role=User.Role.PROJECT_MANAGER,
        )
        cls.sup = User.objects.create_user(
            username='ext_sup',
            email='ext_sup@infratrack.local',
            password=cls.password,
            first_name='Ext',
            last_name='Sup',
            role=User.Role.SITE_SUPERVISOR,
        )

    def test_root_redirect_anonymous_goes_to_login(self):
        resp = self.client.get(reverse('accounts:root'))
        self.assertRedirects(resp, reverse('accounts:login'))

    def test_root_redirect_admin_and_pm_go_to_main_dashboard(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.get(reverse('accounts:root')), reverse('dashboard:main_dashboard'))
        self.client.force_login(self.pm)
        self.assertRedirects(self.client.get(reverse('accounts:root')), reverse('dashboard:main_dashboard'))

    def test_root_redirect_supervisor_goes_to_supervisor_dashboard(self):
        self.client.force_login(self.sup)
        self.assertRedirects(
            self.client.get(reverse('accounts:root')), reverse('dashboard:supervisor_dashboard')
        )

    def test_post_login_redirect_view_routes_by_role(self):
        self.client.force_login(self.pm)
        self.assertRedirects(
            self.client.get(reverse('accounts:post_login_redirect')), reverse('dashboard:main_dashboard')
        )
        self.client.force_login(self.sup)
        self.assertRedirects(
            self.client.get(reverse('accounts:post_login_redirect')),
            reverse('dashboard:supervisor_dashboard'),
        )

    def test_login_next_param_blocks_open_redirect(self):
        resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.pm.email, 'password': self.password, 'next': 'https://evil.example.com'},
        )
        self.assertRedirects(resp, reverse('dashboard:main_dashboard'))

    def test_login_next_param_prevents_supervisor_going_to_main_dashboard(self):
        resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.sup.email, 'password': self.password, 'next': '/dashboard/'},
        )
        self.assertRedirects(resp, reverse('dashboard:supervisor_dashboard'))

    def test_user_signal_creates_user_profile_automatically(self):
        from accounts.models import UserProfile

        self.assertTrue(UserProfile.objects.filter(user=self.pm).exists())

    def test_user_save_normalizes_email_lowercase_and_superuser_role(self):
        su = User.objects.create_superuser(
            username='su_norm',
            email='SU.Norm@InfraTrack.LOCAL',
            password=self.password,
        )
        self.assertEqual(su.email, 'su.norm@infratrack.local')
        self.assertEqual(su.role, User.Role.ADMIN)

    def test_settings_get_displays_profile_and_identity(self):
        self.client.force_login(self.sup)
        resp = self.client.get(reverse('accounts:settings'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'ext_sup')
        self.assertContains(resp, 'Site Supervisor')

    def test_settings_post_updates_user_and_profile_fields(self):
        self.client.force_login(self.sup)
        resp = self.client.post(
            reverse('accounts:settings'),
            {
                'action': 'update_profile',
                'full_name': 'Updated Supervisor',
                'email': self.sup.email,
                'phone': '9876543210',
                'department': 'Bridges',
                'employee_id': 'EMP-88',
                'organization': 'InfraBuild Corp',
                'designation': 'Lead Inspector',
                'bio': '10 years field supervision.',
            },
        )
        self.assertRedirects(resp, reverse('accounts:settings'))
        self.sup.refresh_from_db()
        self.assertEqual(self.sup.display_name, 'Updated Supervisor')
        self.assertEqual(self.sup.phone, '9876543210')
        self.assertEqual(self.sup.profile.employee_id, 'EMP-88')
        self.assertEqual(self.sup.profile.organization, 'InfraBuild Corp')

    def test_settings_post_cannot_escalate_role_or_flags(self):
        self.client.force_login(self.sup)
        self.client.post(
            reverse('accounts:settings'),
            {
                'action': 'update_profile',
                'full_name': 'Supervisor Attempt',
                'email': self.sup.email,
                'role': User.Role.ADMIN,
                'is_superuser': 'true',
                'is_staff': 'true',
            },
        )
        self.sup.refresh_from_db()
        self.assertEqual(self.sup.role, User.Role.SITE_SUPERVISOR)
        self.assertFalse(self.sup.is_superuser)
        self.assertFalse(self.sup.is_staff)

    def test_settings_post_rejects_short_full_name(self):
        self.client.force_login(self.sup)
        resp = self.client.post(reverse('accounts:settings'), {'full_name': 'A'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'at least 2 characters')

    def test_user_management_status_filter_active_and_inactive(self):
        inactive = User.objects.create_user(
            username='ext_inactive',
            email='ext_inactive@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
            is_active=False,
        )
        self.client.force_login(self.admin)
        resp_inact = self.client.get(reverse('accounts:user_management'), {'status': 'inactive'})
        self.assertContains(resp_inact, inactive.email)
        self.assertNotContains(resp_inact, self.pm.email)

    def test_user_management_pagination_respects_ten_per_page(self):
        for idx in range(11):
            User.objects.create_user(
                username=f'pg_user_{idx:02d}',
                email=f'pg_user_{idx:02d}@infratrack.local',
                password=self.password,
                role=User.Role.SITE_SUPERVISOR,
            )
        self.client.force_login(self.admin)
        page1 = self.client.get(reverse('accounts:user_management'))
        page2 = self.client.get(reverse('accounts:user_management'), {'page': '2'})
        self.assertEqual(len(page1.context['users']), 10)
        self.assertGreaterEqual(len(page2.context['users']), 4)

    def test_user_detail_view_lists_managed_and_supervised_projects(self):
        from datetime import timedelta
        from django.utils import timezone
        from projects.models import Project

        today = timezone.localdate()
        proj = Project.objects.create(
            name='Assigned Detail Tower',
            code='ADT-1',
            start_date=today,
            end_date=today + timedelta(days=10),
            manager=self.pm,
        )
        proj.supervisors.add(self.sup)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('accounts:user_detail', kwargs={'pk': self.sup.pk}))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Assigned Detail Tower')

    def test_user_crud_records_activity_history_entries(self):
        from projects.models import ActivityHistory

        self.client.force_login(self.admin)
        self.client.post(
            reverse('accounts:user_create'),
            {
                'full_name': 'Audit User',
                'username': 'audit_u1',
                'email': 'audit_u1@infratrack.local',
                'role': User.Role.SITE_SUPERVISOR,
                'is_active': 'on',
                'password1': 'AuditPass!2026',
                'password2': 'AuditPass!2026',
            },
        )
        self.assertTrue(
            ActivityHistory.objects.filter(
                entity_type='User',
                action=ActivityHistory.Action.CREATE,
                summary__icontains='audit_u1',
            ).exists()
        )

    def test_register_handles_concurrent_integrity_error_gracefully(self):
        from unittest.mock import patch
        from django.db import IntegrityError

        with patch('accounts.forms.RegisterForm.save', side_effect=IntegrityError('UNIQUE constraint failed: accounts_user.email')):
            resp = self.client.post(
                reverse('accounts:register'),
                {
                    'full_name': 'Race User',
                    'username': 'race_u1',
                    'email': 'race_u1@infratrack.local',
                    'role': User.Role.PROJECT_MANAGER,
                    'password1': 'RaceStrong!2026',
                    'password2': 'RaceStrong!2026',
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'email address already exists')


class DeepProfileAndSettingsAuditTests(TestCase):
    """Comprehensive tests for Profile, Settings, Password Change, RBAC, Validation, and End-to-End Workflows."""

    def setUp(self):
        self.password = 'AuditStrong!2026'
        self.admin = User.objects.create_user(
            username='audit_admin',
            email='audit_admin@infratrack.local',
            password=self.password,
            first_name='Alice',
            last_name='Admin',
            role=User.Role.ADMIN,
            is_staff=True,
            is_superuser=True,
        )
        self.pm = User.objects.create_user(
            username='audit_pm',
            email='audit_pm@infratrack.local',
            password=self.password,
            first_name='Rohan',
            last_name='Manager',
            role=User.Role.PROJECT_MANAGER,
        )
        self.sup = User.objects.create_user(
            username='audit_sup',
            email='audit_sup@infratrack.local',
            password=self.password,
            first_name='Kiran',
            last_name='Supervisor',
            role=User.Role.SITE_SUPERVISOR,
        )
        today = timezone.localdate()
        self.project = Project.objects.create(
            code='AUD-001',
            name='Metro Corridor QA',
            start_date=today - timedelta(days=5),
            end_date=today + timedelta(days=30),
            manager=self.pm,
            created_by=self.admin,
        )
        self.project.supervisors.add(self.sup)
        ProjectAssignment.objects.create(
            project=self.project,
            user=self.sup,
            role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
            assigned_by=self.pm,
        )

    def test_signal_creates_single_profile_and_skips_raw(self):
        self.assertEqual(UserProfile.objects.filter(user=self.admin).count(), 1)
        self.assertEqual(UserProfile.objects.filter(user=self.pm).count(), 1)
        self.assertEqual(UserProfile.objects.filter(user=self.sup).count(), 1)

        from accounts.signals import ensure_user_profile

        raw_user = User(username='raw_only', email='raw@infratrack.local')
        raw_user.pk = 99999
        ensure_user_profile(User, raw_user, created=True, raw=True)
        self.assertFalse(UserProfile.objects.filter(user_id=99999).exists())

    def test_profile_settings_validation_required_duplicate_phone_and_xss(self):
        self.client.force_login(self.pm)
        # Blank email rejected
        resp_blank_email = self.client.post(
            reverse('accounts:settings'),
            {'action': 'update_profile', 'full_name': 'Rohan Manager', 'email': ''},
        )
        self.assertEqual(resp_blank_email.status_code, 200)
        self.assertContains(resp_blank_email, 'Email address is required.')

        # Duplicate email rejected (case-insensitive)
        resp_dup_email = self.client.post(
            reverse('accounts:settings'),
            {'action': 'update_profile', 'full_name': 'Rohan Manager', 'email': 'AUDIT_ADMIN@INFRATRACK.LOCAL'},
        )
        self.assertEqual(resp_dup_email.status_code, 200)
        self.assertContains(resp_dup_email, 'Another account with this email address already exists.')

        # Invalid phone rejected
        resp_bad_phone = self.client.post(
            reverse('accounts:settings'),
            {
                'action': 'update_profile',
                'full_name': 'Rohan Manager',
                'email': self.pm.email,
                'phone': 'not-a-phone!<x>',
            },
        )
        self.assertEqual(resp_bad_phone.status_code, 200)
        self.assertContains(resp_bad_phone, 'Enter a valid phone number')

        # International phone and XSS special characters escaped safely
        resp_ok = self.client.post(
            reverse('accounts:settings'),
            {
                'action': 'update_profile',
                'full_name': 'Rohan <script>alert(1)</script>',
                'email': self.pm.email,
                'phone': '+91 98765-43210',
                'bio': 'Notes <img src=x onerror=alert(1)>',
            },
            follow=True,
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.assertNotContains(resp_ok, '<script>alert(1)</script>')
        self.assertContains(resp_ok, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.pm.refresh_from_db()
        self.assertEqual(self.pm.phone, '+91 98765-43210')

    def test_in_app_password_change_validation_and_session_persistence(self):
        self.client.force_login(self.sup)
        # Wrong current password
        resp_wrong = self.client.post(
            reverse('accounts:settings'),
            {
                'action': 'change_password',
                'old_password': 'WrongCurrentPassword!',
                'new_password1': 'NewSupStrong!2026',
                'new_password2': 'NewSupStrong!2026',
            },
        )
        self.assertEqual(resp_wrong.status_code, 200)
        self.assertContains(resp_wrong, 'Your old password was entered incorrectly')

        # Mismatched confirmation
        resp_mismatch = self.client.post(
            reverse('accounts:settings'),
            {
                'action': 'change_password',
                'old_password': self.password,
                'new_password1': 'NewSupStrong!2026',
                'new_password2': 'DifferentPass!2026',
            },
        )
        self.assertEqual(resp_mismatch.status_code, 200)
        self.assertContains(resp_mismatch, 'password fields didn')

        # Valid change preserves active session, logs history, rejects old password on re-login
        resp_ok = self.client.post(
            reverse('accounts:settings'),
            {
                'action': 'change_password',
                'old_password': self.password,
                'new_password1': 'NewSupStrong!2026',
                'new_password2': 'NewSupStrong!2026',
            },
        )
        self.assertRedirects(resp_ok, reverse('accounts:settings'))
        # Session remains authenticated
        self.assertEqual(self.client.get(reverse('accounts:settings')).status_code, 200)
        self.assertTrue(
            ActivityHistory.objects.filter(
                user=self.sup,
                entity_type='User',
                action=ActivityHistory.Action.UPDATE,
                summary__icontains='Changed account password',
            ).exists()
        )

        # Logout, old password fails, new password succeeds
        self.client.post(reverse('accounts:logout'))
        fail_login = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.sup.username, 'password': self.password},
        )
        self.assertEqual(fail_login.status_code, 200)
        ok_login = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.sup.username, 'password': 'NewSupStrong!2026'},
        )
        self.assertRedirects(ok_login, reverse('dashboard:supervisor_dashboard'))

    def test_end_to_end_profile_consistency_for_all_three_roles(self):
        role_cases = [
            (self.admin, 'dashboard:main_dashboard', 'Admin Org Updated'),
            (self.pm, 'dashboard:main_dashboard', 'PM Org Updated'),
            (self.sup, 'dashboard:supervisor_dashboard', 'Sup Org Updated'),
        ]
        for account, dash_url, org_name in role_cases:
            new_name = f'{account.username.upper()} Updated Name'
            new_email = f'{account.username}_updated@infratrack.local'
            self.client.force_login(account)
            resp = self.client.post(
                reverse('accounts:settings'),
                {
                    'action': 'update_profile',
                    'full_name': new_name,
                    'email': new_email,
                    'phone': '+1 (555) 234-5678',
                    'department': 'QA Engineering',
                    'employee_id': f'EMP-{account.pk}',
                    'organization': org_name,
                    'designation': 'Lead QA',
                    'bio': 'Verified persistence.',
                },
            )
            self.assertRedirects(resp, reverse('accounts:settings'))

            # Check navigation header & dashboard reflection + logout/login persistence
            dash_resp = self.client.get(reverse(dash_url))
            self.assertEqual(dash_resp.status_code, 200)
            self.assertContains(dash_resp, new_name)
            self.assertContains(dash_resp, reverse('accounts:settings'))

            # Change password and re-authenticate
            pw_resp = self.client.post(
                reverse('accounts:settings'),
                {
                    'action': 'change_password',
                    'old_password': self.password,
                    'new_password1': f'Rotated!{account.pk}2026',
                    'new_password2': f'Rotated!{account.pk}2026',
                },
            )
            self.assertRedirects(pw_resp, reverse('accounts:settings'))
            self.client.post(reverse('accounts:logout'))
            login_resp = self.client.post(
                reverse('accounts:login'),
                {'identifier': new_email, 'password': f'Rotated!{account.pk}2026'},
            )
            self.assertRedirects(login_resp, reverse(dash_url))

        # Admin user detail shows extended UserProfile info consistently
        self.admin.refresh_from_db()
        self.client.force_login(self.admin)
        detail_resp = self.client.get(reverse('accounts:user_detail', kwargs={'pk': self.sup.pk}))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, 'Sup Org Updated')
        self.assertContains(detail_resp, 'Lead QA')
        self.assertContains(detail_resp, 'Verified persistence.')

    def test_cross_user_isolation_supervisor_links_and_smtp_failure_handling(self):
        # Unauthenticated redirected cleanly with ?next=
        anon_resp = self.client.get(reverse('accounts:settings'))
        self.assertRedirects(anon_resp, f"{reverse('accounts:login')}?next={reverse('accounts:settings')}")

        # Failed login retry keeps next hidden field
        retry_resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': self.sup.username, 'password': 'WrongPassword!', 'next': '/settings/'},
        )
        self.assertEqual(retry_resp.status_code, 200)
        self.assertContains(retry_resp, 'name="next" value="/settings/"')

        # Supervisor blocked from editing Admin profile or escalating own role
        self.client.force_login(self.sup)
        self.assertRedirects(
            self.client.post(reverse('accounts:user_edit', kwargs={'pk': self.admin.pk}), {'full_name': 'Hacked'}),
            reverse('dashboard:supervisor_dashboard'),
        )
        self.assertRedirects(
            self.client.post(reverse('accounts:user_toggle_active', kwargs={'pk': self.admin.pk})),
            reverse('dashboard:supervisor_dashboard'),
        )

        # Supervisor on project detail sees Back to Dashboard (no dead All Projects or Reports links)
        proj_resp = self.client.get(reverse('projects:project_detail', kwargs={'pk': self.project.pk}))
        self.assertEqual(proj_resp.status_code, 200)
        self.assertContains(proj_resp, reverse('dashboard:supervisor_dashboard'))
        self.assertNotContains(proj_resp, f'href="{reverse("projects:project_list")}"')
        self.assertNotContains(proj_resp, reverse('projects:analytics'))

        # Forgot-password handles SMTP error gracefully without 500
        self.client.post(reverse('accounts:logout'))
        with patch('django.contrib.auth.forms.PasswordResetForm.save', side_effect=smtplib.SMTPException('Connection refused')):
            reset_resp = self.client.post(
                reverse('accounts:password_reset'),
                {'email': self.pm.email},
            )
            self.assertEqual(reset_resp.status_code, 200)
            self.assertContains(reset_resp, 'email delivery is unavailable')



