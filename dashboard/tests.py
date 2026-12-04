from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from projects.models import (
    ActivityNotification,
    DailyProgressLog,
    NotificationReadReceipt,
    Project,
    ProjectDocument,
    ScheduleActivity,
)
from projects.services import sync_project_assignments

import tempfile

User = get_user_model()


class DashboardAndMetricsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.password = 'DashStrong!2026'

        cls.admin = User.objects.create_user(
            username='dash_admin',
            email='dash_admin@infratrack.local',
            password=cls.password,
            first_name='Dash',
            last_name='Admin',
            role=User.Role.ADMIN,
        )
        cls.pm1 = User.objects.create_user(
            username='dash_pm1',
            email='dash_pm1@infratrack.local',
            password=cls.password,
            first_name='Dash',
            last_name='PM1',
            role=User.Role.PROJECT_MANAGER,
        )
        cls.pm2 = User.objects.create_user(
            username='dash_pm2',
            email='dash_pm2@infratrack.local',
            password=cls.password,
            first_name='Dash',
            last_name='PM2',
            role=User.Role.PROJECT_MANAGER,
        )
        cls.sup1 = User.objects.create_user(
            username='dash_sup1',
            email='dash_sup1@infratrack.local',
            password=cls.password,
            first_name='Dash',
            last_name='Sup1',
            role=User.Role.SITE_SUPERVISOR,
        )
        cls.sup2 = User.objects.create_user(
            username='dash_sup2',
            email='dash_sup2@infratrack.local',
            password=cls.password,
            first_name='Dash',
            last_name='Sup2',
            role=User.Role.SITE_SUPERVISOR,
        )

        # Active on-track project managed by pm1, supervised by sup1
        cls.proj_active = Project.objects.create(
            name='Active Flyover',
            code='DF-001',
            status=Project.Status.ACTIVE,
            start_date=cls.today - timedelta(days=10),
            end_date=cls.today + timedelta(days=20),
            manager=cls.pm1,
            created_by=cls.pm1,
        )
        cls.proj_active.supervisors.add(cls.sup1)
        sync_project_assignments(cls.proj_active, acting_user=cls.pm1)

        # Delayed active project managed by pm1, supervised by sup1
        cls.proj_delayed = Project.objects.create(
            name='Delayed Metro',
            code='DF-002',
            status=Project.Status.ACTIVE,
            start_date=cls.today - timedelta(days=20),
            end_date=cls.today - timedelta(days=2),
            manager=cls.pm1,
            created_by=cls.pm1,
        )
        cls.proj_delayed.supervisors.add(cls.sup1)
        sync_project_assignments(cls.proj_delayed, acting_user=cls.pm1)

        # Completed project owned by pm2, supervised by sup2
        cls.proj_completed = Project.objects.create(
            name='Completed Tunnel',
            code='DF-003',
            status=Project.Status.COMPLETED,
            start_date=cls.today - timedelta(days=40),
            end_date=cls.today - timedelta(days=5),
            manager=cls.pm2,
            created_by=cls.pm2,
        )
        cls.proj_completed.supervisors.add(cls.sup2)
        sync_project_assignments(cls.proj_completed, acting_user=cls.pm2)

        cls.act_today = ScheduleActivity.objects.create(
            project=cls.proj_active,
            activity_id='DF-A1',
            name='Girder Erection',
            planned_start=cls.today - timedelta(days=5),
            planned_end=cls.today + timedelta(days=10),
            planned_quantity=Decimal('100.00'),
            unit='units',
            weight=Decimal('100.00'),
            assigned_supervisor=cls.sup1,
        )
        cls.act_overdue = ScheduleActivity.objects.create(
            project=cls.proj_delayed,
            activity_id='DF-A2',
            name='Overdue Track Slab',
            planned_start=cls.today - timedelta(days=15),
            planned_end=cls.today - timedelta(days=3),
            planned_quantity=Decimal('100.00'),
            unit='m',
            weight=Decimal('100.00'),
            assigned_supervisor=cls.sup1,
        )
        cls.act_completed_past = ScheduleActivity.objects.create(
            project=cls.proj_completed,
            activity_id='DF-A3',
            name='Completed Lining',
            planned_start=cls.today - timedelta(days=30),
            planned_end=cls.today - timedelta(days=6),
            planned_quantity=Decimal('50.00'),
            unit='m',
            weight=Decimal('100.00'),
            assigned_supervisor=cls.sup2,
        )
        DailyProgressLog.objects.create(
            project=cls.proj_completed,
            activity=cls.act_completed_past,
            submitted_by=cls.sup2,
            report_date=cls.today - timedelta(days=6),
            quantity_completed=Decimal('50.00'),
            status=DailyProgressLog.Status.APPROVED,
            needs_review=False,
        )
        DailyProgressLog.objects.create(
            project=cls.proj_active,
            activity=cls.act_today,
            submitted_by=cls.sup1,
            report_date=cls.today,
            quantity_completed=Decimal('10.00'),
            work_description='Daily girder check',
            status=DailyProgressLog.Status.SUBMITTED,
            needs_review=False,
        )

    def test_main_dashboard_accessible_for_admin_and_pm(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('dashboard:main_dashboard')).status_code, 200)
        self.client.force_login(self.pm1)
        self.assertEqual(self.client.get(reverse('dashboard:main_dashboard')).status_code, 200)

    def test_main_dashboard_redirects_site_supervisor(self):
        self.client.force_login(self.sup1)
        resp = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertRedirects(resp, reverse('dashboard:supervisor_dashboard'))

    def test_main_dashboard_scopes_projects_for_pm_vs_admin(self):
        self.client.force_login(self.pm1)
        pm_resp = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertContains(pm_resp, 'Active Flyover')
        self.assertNotContains(pm_resp, 'Completed Tunnel')

        self.client.force_login(self.admin)
        admin_resp = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertContains(admin_resp, 'Active Flyover')
        self.assertContains(admin_resp, 'Completed Tunnel')

    def test_main_dashboard_kpi_counts_active_completed_delayed_on_track(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertEqual(resp.context['total_projects'], 3)
        self.assertEqual(resp.context['active_projects'], 2)
        self.assertEqual(resp.context['completed_projects'], 1)
        self.assertGreaterEqual(resp.context['delayed_projects'], 1)

    def test_main_dashboard_date_filter_and_reversed_date_swap(self):
        self.client.force_login(self.admin)
        d1 = (self.today - timedelta(days=5)).isoformat()
        d2 = (self.today + timedelta(days=5)).isoformat()
        resp = self.client.get(reverse('dashboard:main_dashboard'), {'date_from': d2, 'date_to': d1})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['date_from'], d1)
        self.assertEqual(resp.context['date_to'], d2)

    def test_main_dashboard_invalid_date_query_handled_safely(self):
        self.client.force_login(self.admin)
        resp = self.client.get(
            reverse('dashboard:main_dashboard'),
            {'date_from': 'not-a-date', 'date_to': '99-99-9999'},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['date_from'], '')
        self.assertEqual(resp.context['date_to'], '')

    def test_main_dashboard_project_filter_isolates_selected_project(self):
        self.client.force_login(self.admin)
        resp = self.client.get(
            reverse('dashboard:main_dashboard'),
            {'project': str(self.proj_active.pk)},
        )
        self.assertEqual(resp.context['total_projects'], 1)
        self.assertEqual(resp.context['project_rows'][0]['project'].pk, self.proj_active.pk)

    def test_main_dashboard_chart_payload_present_in_context(self):
        self.client.force_login(self.pm1)
        resp = self.client.get(reverse('dashboard:main_dashboard'))
        payload = resp.context['chart_payload']
        self.assertIn('overallActual', payload)
        self.assertIn('labels', payload)
        self.assertIn('plannedSeries', payload)
        self.assertIn('actualSeries', payload)

    def test_supervisor_dashboard_shows_only_assigned_projects(self):
        self.client.force_login(self.sup1)
        resp = self.client.get(reverse('dashboard:supervisor_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Active Flyover')
        self.assertNotContains(resp, 'Completed Tunnel')

    def test_supervisor_dashboard_shows_active_today_and_overdue_activities(self):
        self.client.force_login(self.sup1)
        resp = self.client.get(reverse('dashboard:supervisor_dashboard'))
        act_names = [row['activity'].name for row in resp.context['todays_activities']]
        self.assertIn('Girder Erection', act_names)
        self.assertIn('Overdue Track Slab', act_names)

    def test_supervisor_dashboard_excludes_completed_past_activities(self):
        self.client.force_login(self.sup2)
        resp = self.client.get(reverse('dashboard:supervisor_dashboard'))
        act_names = [row['activity'].name for row in resp.context['todays_activities']]
        self.assertNotIn('Completed Lining', act_names)

    def test_supervisor_dashboard_lists_pending_submissions_and_recent_docs(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                ProjectDocument.objects.create(
                    project=self.proj_active,
                    activity=self.act_today,
                    uploaded_by=self.sup1,
                    title='Morning Site Snapshot',
                    file=SimpleUploadedFile('snap.jpg', b'img-bytes', content_type='image/jpeg'),
                )
                self.client.force_login(self.sup1)
                resp = self.client.get(reverse('dashboard:supervisor_dashboard'))
                self.assertEqual(resp.context['pending_count'], 1)
                self.assertContains(resp, '1 pending review')
                self.assertEqual(resp.context['recent_documents'][0].title, 'Morning Site Snapshot')

    def test_supervisor_dashboard_unread_notification_count_uses_read_receipts(self):
        notif = ActivityNotification.objects.create(
            project=self.proj_active,
            category=ActivityNotification.Category.PROJECT,
            title='Shared Project Alert',
        )
        self.client.force_login(self.sup1)
        resp_before = self.client.get(reverse('dashboard:supervisor_dashboard'))
        self.assertEqual(resp_before.context['unread_notification_count'], 1)

        NotificationReadReceipt.objects.create(notification=notif, user=self.sup1)
        resp_after = self.client.get(reverse('dashboard:supervisor_dashboard'))
        self.assertEqual(resp_after.context['unread_notification_count'], 0)

    def test_admin_and_pm_can_view_supervisor_dashboard_safely(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('dashboard:supervisor_dashboard')).status_code, 200)
        self.client.force_login(self.pm1)
        self.assertEqual(self.client.get(reverse('dashboard:supervisor_dashboard')).status_code, 200)
