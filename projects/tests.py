import io
import json
import tempfile
from datetime import timedelta
from decimal import Decimal

from pathlib import Path

from botocore.exceptions import ClientError
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from projects.linking import link_progress_to_activity
from projects.services import get_unread_notification_count, open_protected_media_file
from projects.models import (
    ActivityHistory,
    ActivityMatch,
    ActivityNotification,
    DailyProgress,
    DailyProgressLog,
    Notification,
    NotificationReadReceipt,
    ProgressReview,
    Project,
    ProjectAssignment,
    ProjectDocument,
    ScheduleActivity,
)

User = get_user_model()


class MainDashboardTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraDash!2026'

        self.admin = User.objects.create_user(
            username='dash_admin',
            email='dash_admin@infratrack.local',
            password=self.password,
            first_name='Harsh',
            last_name='Kumar',
            role=User.Role.ADMIN,
        )
        self.pm_one = User.objects.create_user(
            username='pm_one',
            email='pm_one@infratrack.local',
            password=self.password,
            first_name='Meera',
            last_name='Patel',
            role=User.Role.PROJECT_MANAGER,
        )
        self.pm_two = User.objects.create_user(
            username='pm_two',
            email='pm_two@infratrack.local',
            password=self.password,
            first_name='Vikram',
            last_name='Rao',
            role=User.Role.PROJECT_MANAGER,
        )
        self.supervisor = User.objects.create_user(
            username='sup_one',
            email='sup_one@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )

        # Project 1 (PM One): Active & On Track (100% actual vs 100% planned)
        self.proj_ontrack = Project.objects.create(
            name='Skyline Tower',
            code='INF-201',
            location='Downtown',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=20),
            end_date=self.today + timedelta(days=20),
            manager=self.pm_one,
            created_by=self.admin,
        )
        act1 = ScheduleActivity.objects.create(
            project=self.proj_ontrack,
            wbs_code='WBS-1',
            name='Structural Frame',
            planned_start=self.today - timedelta(days=20),
            planned_end=self.today - timedelta(days=1),
            weight=Decimal('100.00'),
            planned_quantity=Decimal('100.00'),
            unit='%',
        )
        DailyProgressLog.objects.create(
            project=self.proj_ontrack,
            activity=act1,
            submitted_by=self.supervisor,
            report_date=self.today - timedelta(days=2),
            quantity_completed=Decimal('100.00'),
            status=DailyProgressLog.Status.APPROVED,
        )

        # Project 2 (PM Two): Active & Delayed (20% actual vs 100% planned)
        self.proj_delayed = Project.objects.create(
            name='Riverfront Viaduct',
            code='INF-202',
            location='East Basin',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=30),
            end_date=self.today + timedelta(days=10),
            manager=self.pm_two,
            created_by=self.admin,
        )
        act2 = ScheduleActivity.objects.create(
            project=self.proj_delayed,
            wbs_code='WBS-2',
            name='Pier Foundations',
            planned_start=self.today - timedelta(days=30),
            planned_end=self.today - timedelta(days=5),
            weight=Decimal('100.00'),
            planned_quantity=Decimal('100.00'),
            unit='%',
        )
        DailyProgressLog.objects.create(
            project=self.proj_delayed,
            activity=act2,
            submitted_by=self.supervisor,
            report_date=self.today - timedelta(days=6),
            quantity_completed=Decimal('20.00'),
            status=DailyProgressLog.Status.APPROVED,
        )
        # Unapproved (submitted) log must NOT count toward approved actual progress
        DailyProgressLog.objects.create(
            project=self.proj_delayed,
            activity=act2,
            submitted_by=self.supervisor,
            report_date=self.today - timedelta(days=4),
            quantity_completed=Decimal('40.00'),
            status=DailyProgressLog.Status.SUBMITTED,
        )
        # Rejected log must NOT inflate actual progress
        DailyProgressLog.objects.create(
            project=self.proj_delayed,
            activity=act2,
            submitted_by=self.supervisor,
            report_date=self.today - timedelta(days=3),
            quantity_completed=Decimal('80.00'),
            status=DailyProgressLog.Status.REJECTED,
        )

        # Project 3 (PM One): Completed (100% actual, 100% planned)
        self.proj_completed = Project.objects.create(
            name='Substation North',
            code='INF-203',
            location='Zone 4',
            status=Project.Status.COMPLETED,
            start_date=self.today - timedelta(days=60),
            end_date=self.today - timedelta(days=5),
            manager=self.pm_one,
            created_by=self.admin,
        )

        ActivityNotification.objects.create(
            project=self.proj_ontrack,
            actor=self.supervisor,
            category=ActivityNotification.Category.PROGRESS,
            title='New progress submitted for Skyline Tower',
        )
        ActivityNotification.objects.create(
            project=self.proj_delayed,
            actor=self.pm_two,
            category=ActivityNotification.Category.ALERT,
            title='Riverfront Viaduct delayed against baseline',
        )

    def test_admin_sees_all_database_computed_kpis_and_chart_data(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertEqual(response.status_code, 200)

        # Totals computed from 3 DB projects:
        # 2 Active (1 On Track, 1 Delayed), 1 Completed -> On Track = 2, Delayed = 1
        # Planned = (100 + 100 + 100) / 3 = 100.0%
        # Actual = (100 + 20 + 100) / 3 = 73.3%
        self.assertEqual(response.context['total_projects'], 3)
        self.assertEqual(response.context['active_projects'], 2)
        self.assertEqual(response.context['completed_projects'], 1)
        self.assertEqual(response.context['on_track_projects'], 2)
        self.assertEqual(response.context['delayed_projects'], 1)
        self.assertEqual(response.context['overall_planned_progress'], 100.0)
        self.assertEqual(response.context['overall_actual_progress'], 73.3)

        self.assertContains(response, 'chart.umd.min.js')
        self.assertContains(response, 'projectProgressDonut')
        self.assertContains(response, 'plannedVsActualChart')
        self.assertContains(response, 'New progress submitted for Skyline Tower')
        self.assertContains(response, 'Riverfront Viaduct delayed against baseline')

        chart_json = response.context['chart_payload']
        self.assertEqual(chart_json['overallActual'], 73.3)
        self.assertEqual(len(chart_json['labels']), 3)

    def test_project_manager_sees_only_permitted_projects(self):
        self.client.force_login(self.pm_one)
        response = self.client.get(reverse('dashboard:main_dashboard'))
        self.assertEqual(response.status_code, 200)

        # PM One manages Skyline Tower (100%) and Substation North (100%), not Riverfront Viaduct
        self.assertEqual(response.context['total_projects'], 2)
        self.assertEqual(response.context['delayed_projects'], 0)
        self.assertEqual(response.context['overall_actual_progress'], 100.0)
        self.assertContains(response, 'Skyline Tower')
        self.assertNotContains(response, 'Riverfront Viaduct')

        # PM One cannot open PM Two's project detail
        forbidden_detail = self.client.get(
            reverse('projects:project_detail', kwargs={'pk': self.proj_delayed.pk})
        )
        self.assertEqual(forbidden_detail.status_code, 404)

    def test_dashboard_project_and_date_filters(self):
        self.client.force_login(self.admin)

        # Filter to only the delayed project
        proj_resp = self.client.get(
            reverse('dashboard:main_dashboard'),
            {'project': str(self.proj_delayed.pk)},
        )
        self.assertEqual(proj_resp.status_code, 200)
        self.assertEqual(proj_resp.context['total_projects'], 1)
        self.assertEqual(proj_resp.context['delayed_projects'], 1)
        self.assertEqual(proj_resp.context['overall_actual_progress'], 20.0)

        # Date filter before any progress log for Riverfront Viaduct was submitted
        early_date = (self.today - timedelta(days=10)).isoformat()
        date_resp = self.client.get(
            reverse('dashboard:main_dashboard'),
            {'project': str(self.proj_delayed.pk), 'date_to': early_date},
        )
        self.assertEqual(date_resp.status_code, 200)
        self.assertEqual(date_resp.context['overall_actual_progress'], 0.0)

    def test_connected_navigation_routes_work_and_enforce_auth(self):
        protected_urls = [
            reverse('projects:project_list'),
            reverse('projects:project_detail', kwargs={'pk': self.proj_ontrack.pk}),
            reverse('projects:analytics'),
            reverse('projects:notifications'),
            reverse('accounts:settings'),
            reverse('accounts:user_management'),
        ]
        for url in protected_urls:
            anon_resp = self.client.get(url)
            self.assertEqual(anon_resp.status_code, 302)
            self.assertIn(reverse('accounts:login'), anon_resp.url)

        self.client.force_login(self.admin)
        for url in protected_urls:
            ok_resp = self.client.get(url)
            self.assertEqual(ok_resp.status_code, 200)

        # Mark notifications read (per-user unread count becomes 0)
        mark_resp = self.client.post(reverse('projects:mark_notifications_read'), follow=True)
        self.assertEqual(mark_resp.status_code, 200)
        self.assertEqual(
            get_unread_notification_count(self.admin, Project.objects.for_user(self.admin)),
            0,
        )


class ProjectListingAndCrudTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraList!2026'

        self.admin = User.objects.create_user(
            username='list_admin',
            email='list_admin@infratrack.local',
            password=self.password,
            role=User.Role.ADMIN,
        )
        self.pm_one = User.objects.create_user(
            username='list_pm_one',
            email='list_pm_one@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
        )
        self.pm_two = User.objects.create_user(
            username='list_pm_two',
            email='list_pm_two@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
        )

        self.project_admin_owned = Project.objects.create(
            name='Skyline Tower',
            code='INF-301',
            location='Gurugram',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=10),
            end_date=self.today + timedelta(days=30),
            manager=self.pm_one,
            created_by=self.admin,
        )
        self.project_pm_two = Project.objects.create(
            name='Coastal Expressway',
            code='INF-302',
            location='Mumbai',
            status=Project.Status.COMPLETED,
            start_date=self.today - timedelta(days=60),
            end_date=self.today - timedelta(days=1),
            manager=self.pm_two,
            created_by=self.pm_two,
        )

    def test_project_listing_search_filters_and_empty_state(self):
        self.client.force_login(self.admin)

        resp = self.client.get(reverse('projects:project_list'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Skyline Tower')
        self.assertContains(resp, 'INF-301')
        self.assertContains(resp, 'Gurugram')
        self.assertContains(resp, 'Coastal Expressway')
        self.assertContains(resp, 'Showing 1 to 2 of 2 projects')

        # Search by code or location
        search_resp = self.client.get(reverse('projects:project_list'), {'q': 'Mumbai'})
        self.assertContains(search_resp, 'Coastal Expressway')
        self.assertNotContains(search_resp, 'Skyline Tower')

        # Filter by status
        status_resp = self.client.get(
            reverse('projects:project_list'), {'status': Project.Status.COMPLETED}
        )
        self.assertContains(status_resp, 'Coastal Expressway')
        self.assertNotContains(status_resp, 'Skyline Tower')

        # Empty search state
        empty_resp = self.client.get(reverse('projects:project_list'), {'q': 'NonExistentSite999'})
        self.assertEqual(empty_resp.status_code, 200)
        self.assertContains(empty_resp, 'No projects found')

    def test_project_listing_pagination(self):
        for idx in range(1, 10):
            Project.objects.create(
                name=f'Bridge Segment {idx}',
                code=f'INF-40{idx}',
                location='Corridor A',
                status=Project.Status.ACTIVE,
                start_date=self.today - timedelta(days=5),
                end_date=self.today + timedelta(days=40),
                manager=self.pm_one,
                created_by=self.admin,
            )

        self.client.force_login(self.admin)
        page1 = self.client.get(reverse('projects:project_list'))
        self.assertEqual(page1.status_code, 200)
        self.assertContains(page1, 'Showing 1 to 8 of 11 projects')

        page2 = self.client.get(reverse('projects:project_list'), {'page': 2})
        self.assertEqual(page2.status_code, 200)
        self.assertContains(page2, 'Showing 9 to 11 of 11 projects')

    def test_create_edit_and_safe_delete_crud_with_permissions(self):
        # PM One creates a new project
        self.client.force_login(self.pm_one)
        create_resp = self.client.post(
            reverse('projects:project_create'),
            {
                'code': 'INF-501',
                'name': 'Smart Park Plaza',
                'location': 'Pune',
                'status': Project.Status.ACTIVE,
                'start_date': self.today.isoformat(),
                'end_date': (self.today + timedelta(days=90)).isoformat(),
                'budget': '1250000.00',
                'manager': self.pm_one.pk,
                'description': 'Urban transit plaza.',
            },
        )
        created_project = Project.objects.get(code='INF-501')
        self.assertRedirects(
            create_resp,
            reverse('projects:project_detail', kwargs={'pk': created_project.pk}),
        )

        # PM One can edit both their created project and the Admin-created project assigned to them
        edit_resp = self.client.post(
            reverse('projects:project_edit', kwargs={'pk': self.project_admin_owned.pk}),
            {
                'code': 'INF-301',
                'name': 'Skyline Tower Phase 1',
                'location': 'Gurugram',
                'status': Project.Status.ACTIVE,
                'start_date': self.project_admin_owned.start_date.isoformat(),
                'end_date': self.project_admin_owned.end_date.isoformat(),
                'budget': '5000000.00',
                'manager': self.pm_one.pk,
                'description': 'Updated name.',
            },
        )
        self.assertRedirects(edit_resp, reverse('projects:project_list'))
        self.project_admin_owned.refresh_from_db()
        self.assertEqual(self.project_admin_owned.name, 'Skyline Tower Phase 1')

        # PM One CANNOT delete the Admin-created project (permission denied -> kept in DB)
        forbidden_del = self.client.post(
            reverse('projects:project_delete', kwargs={'pk': self.project_admin_owned.pk})
        )
        self.assertRedirects(forbidden_del, reverse('projects:project_list'))
        self.assertTrue(Project.objects.filter(pk=self.project_admin_owned.pk).exists())

        # GET on delete URL does NOT delete (safe confirmation required)
        confirm_get = self.client.get(
            reverse('projects:project_delete', kwargs={'pk': created_project.pk})
        )
        self.assertEqual(confirm_get.status_code, 200)
        self.assertTrue(Project.objects.filter(pk=created_project.pk).exists())

        # POST confirms safe deletion for the creator (PM One)
        confirm_post = self.client.post(
            reverse('projects:project_delete', kwargs={'pk': created_project.pk})
        )
        self.assertRedirects(confirm_post, reverse('projects:project_list'))
        self.assertFalse(Project.objects.filter(pk=created_project.pk).exists())

        # PM Two cannot view or edit PM One's assigned project
        self.client.force_login(self.pm_two)
        self.assertEqual(
            self.client.get(
                reverse('projects:project_edit', kwargs={'pk': self.project_admin_owned.pk})
            ).status_code,
            404,
        )

    def test_create_edit_project_validation_and_cover_image_upload(self):
        self.client.force_login(self.admin)

        # Invalid dates (end_date before start_date) and duplicate code rejected
        bad_resp = self.client.post(
            reverse('projects:project_create'),
            {
                'code': 'INF-301',
                'name': 'Bad Dates Project',
                'location': 'Delhi',
                'status': Project.Status.PLANNING,
                'start_date': self.today.isoformat(),
                'end_date': (self.today - timedelta(days=5)).isoformat(),
                'budget': '-100',
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertContains(bad_resp, 'Please review and fix the highlighted fields below')
        self.assertContains(bad_resp, 'project code already exists')
        self.assertContains(bad_resp, 'Budget cannot be negative')
        self.assertContains(bad_resp, 'Expected completion date must be on or after the start date')

        # Valid creation with cover image upload
        img_bytes = io.BytesIO()
        Image.new('RGB', (40, 30), color=(22, 86, 184)).save(img_bytes, format='PNG')
        img_bytes.seek(0)
        uploaded = SimpleUploadedFile('site_cover.png', img_bytes.read(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                create_resp = self.client.post(
                    reverse('projects:project_create'),
                    {
                        'code': 'INF-601',
                        'name': 'Riverside Complex',
                        'description': 'Residential and Commercial Complex',
                        'location': 'Noida',
                        'status': Project.Status.ACTIVE,
                        'start_date': self.today.isoformat(),
                        'end_date': (self.today + timedelta(days=120)).isoformat(),
                        'budget': '9500000.00',
                        'manager': self.pm_one.pk,
                        'cover_image': uploaded,
                    },
                )
                created = Project.objects.get(code='INF-601')
                self.assertRedirects(
                    create_resp,
                    reverse('projects:project_detail', kwargs={'pk': created.pk}),
                )
                self.assertTrue(bool(created.cover_image.name))

                # Appears on both Project Listing and Main Dashboard
                self.assertContains(self.client.get(reverse('projects:project_list')), 'Riverside Complex')
                self.assertContains(self.client.get(reverse('dashboard:main_dashboard')), 'Riverside Complex')


class ProjectScheduleAndLinkingTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraSched!2026'

        self.admin = User.objects.create_user(
            username='sched_admin',
            email='sched_admin@infratrack.local',
            password=self.password,
            role=User.Role.ADMIN,
        )
        self.pm_owner = User.objects.create_user(
            username='sched_pm',
            email='sched_pm@infratrack.local',
            password=self.password,
            first_name='Neha',
            last_name='Verma',
            role=User.Role.PROJECT_MANAGER,
        )
        self.pm_other = User.objects.create_user(
            username='sched_pm_other',
            email='sched_pm_other@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
        )
        self.supervisor = User.objects.create_user(
            username='sched_sup',
            email='sched_sup@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )

        self.project = Project.objects.create(
            name='Skyline Tower',
            code='SKY',
            location='Sector 18',
            description='28-story commercial complex',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=20),
            end_date=self.today + timedelta(days=40),
            manager=self.pm_owner,
            created_by=self.admin,
        )
        self.project.supervisors.add(self.supervisor)

    def test_activity_crud_statuses_and_permissions(self):
        self.client.force_login(self.pm_owner)

        # Create an activity with explicit ID
        resp_create = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': self.project.pk}),
            {
                'activity_id': 'SKY-FND-01',
                'name': 'Foundation Piling',
                'description': 'Bored cast-in-situ piles for tower core',
                'planned_start': (self.today - timedelta(days=20)).isoformat(),
                'planned_end': (self.today - timedelta(days=5)).isoformat(),
                'planned_quantity': '50.00',
                'unit': 'piles',
                'weight': '40.00',
            },
        )
        self.assertRedirects(
            resp_create,
            reverse('projects:project_detail', kwargs={'pk': self.project.pk}),
        )
        act_foundation = ScheduleActivity.objects.get(activity_id='SKY-FND-01')
        self.assertEqual(act_foundation.planned_duration_days, 16)
        self.assertEqual(act_foundation.get_activity_status(self.today), 'Delayed')

        # Duplicate activity_id must fail validation
        dup_resp = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': self.project.pk}),
            {
                'activity_id': 'sky-fnd-01',
                'name': 'Duplicate Test',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=5)).isoformat(),
                'weight': '10',
            },
        )
        self.assertEqual(dup_resp.status_code, 200)
        self.assertContains(dup_resp, 'already in use')

        # Create future activity -> Not Started, auto-generated unique ID
        self.client.post(
            reverse('projects:activity_create', kwargs={'pk': self.project.pk}),
            {
                'activity_id': '',
                'name': 'Facade Glazing',
                'description': 'Curtain wall installation',
                'planned_start': (self.today + timedelta(days=10)).isoformat(),
                'planned_end': (self.today + timedelta(days=25)).isoformat(),
                'planned_quantity': '200.00',
                'unit': 'sqm',
                'weight': '20.00',
            },
        )
        act_facade = ScheduleActivity.objects.get(name='Facade Glazing')
        self.assertTrue(act_facade.activity_id.startswith('SKY-A'))
        self.assertEqual(act_facade.get_activity_status(self.today), 'Not Started')

        # Edit activity
        edit_resp = self.client.post(
            reverse(
                'projects:activity_edit',
                kwargs={'pk': self.project.pk, 'act_pk': act_facade.pk},
            ),
            {
                'activity_id': act_facade.activity_id,
                'name': 'Facade Curtain Glazing',
                'description': 'Curtain wall glass panels',
                'planned_start': act_facade.planned_start.isoformat(),
                'planned_end': act_facade.planned_end.isoformat(),
                'planned_quantity': '200.00',
                'unit': 'sqm',
                'weight': '20.00',
            },
        )
        self.assertRedirects(
            edit_resp,
            reverse('projects:project_detail', kwargs={'pk': self.project.pk}),
        )
        act_facade.refresh_from_db()
        self.assertEqual(act_facade.name, 'Facade Curtain Glazing')

        # Detail page renders Overview, Schedule, and tabs
        detail_resp = self.client.get(
            reverse('projects:project_detail', kwargs={'pk': self.project.pk})
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, 'Project: Skyline Tower')
        self.assertContains(detail_resp, 'Neha Verma')
        self.assertContains(detail_resp, 'SKY-FND-01')
        self.assertContains(detail_resp, 'Facade Curtain Glazing')

        # Safe DELETE: GET does not delete, POST deletes
        del_url = reverse(
            'projects:activity_delete',
            kwargs={'pk': self.project.pk, 'act_pk': act_facade.pk},
        )
        self.assertEqual(self.client.get(del_url).status_code, 200)
        self.assertTrue(ScheduleActivity.objects.filter(pk=act_facade.pk).exists())
        self.client.post(del_url)
        self.assertFalse(ScheduleActivity.objects.filter(pk=act_facade.pk).exists())

        # Unauthorized PM cannot add activities to this project
        self.client.force_login(self.pm_other)
        unauth_resp = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': self.project.pk}),
            {
                'name': 'Unauthorized Task',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=2)).isoformat(),
                'weight': '10',
            },
        )
        self.assertEqual(unauth_resp.status_code, 404)

    def test_intelligent_schedule_linking_and_authorized_review(self):
        act_piling = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='SKY-A001',
            name='Foundation Piling',
            description='Deep concrete bored piles',
            planned_start=self.today - timedelta(days=15),
            planned_end=self.today + timedelta(days=5),
            planned_quantity=Decimal('100.00'),
            unit='piles',
            weight=Decimal('50.00'),
        )
        act_columns = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='SKY-A002',
            name='Column Reinforcement & Shuttering',
            description='Vertical rebar cage and formwork erection',
            planned_start=self.today - timedelta(days=5),
            planned_end=self.today + timedelta(days=20),
            planned_quantity=Decimal('80.00'),
            unit='columns',
            weight=Decimal('50.00'),
        )

        # 1. Exact ID match
        exact = link_progress_to_activity(
            self.project, activity_ref='sky-a001', raw_text='Completed 20 piles'
        )
        self.assertEqual(exact.activity, act_piling)
        self.assertEqual(exact.method, DailyProgressLog.MatchMethod.EXACT_ID)
        self.assertFalse(exact.needs_review)

        # 2. High-confidence text match
        high_text = link_progress_to_activity(
            self.project, raw_text='Foundation Piling deep concrete bored piles'
        )
        self.assertEqual(high_text.activity, act_piling)
        self.assertEqual(high_text.method, DailyProgressLog.MatchMethod.TEXT_HIGH)
        self.assertFalse(high_text.needs_review)

        # 3. Uncertain text match -> flagged for authorized review
        uncertain = link_progress_to_activity(
            self.project, raw_text='vertical rebar shuttering progress'
        )
        self.assertEqual(uncertain.activity, act_columns)
        self.assertTrue(uncertain.needs_review)

        log = DailyProgressLog.objects.create(
            project=self.project,
            activity=uncertain.activity,
            submitted_by=self.supervisor,
            report_date=self.today,
            quantity_completed=Decimal('40.00'),
            raw_activity_text='vertical rebar shuttering progress',
            match_confidence=uncertain.confidence,
            match_method=uncertain.method,
            needs_review=True,
        )

        # Supervisor cannot review/confirm uncertain match; PM owner can
        self.client.force_login(self.pm_owner)
        prog_tab = self.client.get(
            f"{reverse('projects:project_detail', kwargs={'pk': self.project.pk})}?tab=progress"
        )
        self.assertEqual(prog_tab.status_code, 200)
        self.assertContains(prog_tab, 'Uncertain Schedule Matches Pending Review (1)')

        review_resp = self.client.post(
            reverse(
                'projects:progress_link_review',
                kwargs={'pk': self.project.pk, 'log_pk': log.pk},
            ),
            {'activity': act_columns.pk},
        )
        self.assertRedirects(
            review_resp,
            f"{reverse('projects:project_detail', kwargs={'pk': self.project.pk})}?tab=progress",
        )
        log.refresh_from_db()
        self.assertFalse(log.needs_review)
        self.assertEqual(log.match_method, DailyProgressLog.MatchMethod.REVIEWED)
        self.assertEqual(log.reviewed_by, self.pm_owner)

        # Before approval, SUBMITTED log does not count as approved actual progress
        self.assertEqual(act_columns.actual_percent_in_range(), 0.0)

        # Approving the reviewed log updates approved actual progress & status
        self.client.post(
            reverse(
                'projects:progress_log_status',
                kwargs={'pk': self.project.pk, 'log_pk': log.pk},
            ),
            {'decision': DailyProgressLog.Status.APPROVED},
        )
        self.assertEqual(act_columns.actual_percent_in_range(), 50.0)
        self.assertEqual(act_columns.get_activity_status(self.today), 'In Progress')


class ProgressAnalyticsTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraAna!2026'

        self.admin = User.objects.create_user(
            username='ana_admin',
            email='ana_admin@infratrack.local',
            password=self.password,
            role=User.Role.ADMIN,
        )
        self.supervisor = User.objects.create_user(
            username='ana_sup',
            email='ana_sup@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        self.project = Project.objects.create(
            name='Weighted Tower',
            code='WGT-1',
            location='Metro Hub',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=20),
            end_date=self.today + timedelta(days=20),
            manager=self.admin,
            created_by=self.admin,
        )

        # Heavy activity (weight 80) -> 100% planned & 100% approved actual
        self.act_heavy = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='WGT-A001',
            name='Core Structure',
            planned_start=self.today - timedelta(days=20),
            planned_end=self.today - timedelta(days=1),
            planned_quantity=Decimal('100.00'),
            unit='%',
            weight=Decimal('80.00'),
        )
        # Light activity (weight 20) -> 100% planned & 0% approved actual (Delayed)
        self.act_light = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='WGT-A002',
            name='MEP Finishes',
            planned_start=self.today - timedelta(days=15),
            planned_end=self.today - timedelta(days=2),
            planned_quantity=Decimal('100.00'),
            unit='%',
            weight=Decimal('20.00'),
        )

        DailyProgressLog.objects.create(
            project=self.project,
            activity=self.act_heavy,
            submitted_by=self.supervisor,
            report_date=self.today - timedelta(days=3),
            quantity_completed=Decimal('100.00'),
            status=DailyProgressLog.Status.APPROVED,
            needs_review=False,
        )
        # Unreviewed/submitted & uncertain logs on light activity must NOT count
        self.pending_light_log = DailyProgressLog.objects.create(
            project=self.project,
            activity=self.act_light,
            submitted_by=self.supervisor,
            report_date=self.today - timedelta(days=1),
            quantity_completed=Decimal('50.00'),
            status=DailyProgressLog.Status.SUBMITTED,
            needs_review=True,
        )
        DailyProgressLog.objects.create(
            project=self.project,
            activity=self.act_light,
            submitted_by=self.supervisor,
            report_date=self.today,
            quantity_completed=Decimal('100.00'),
            status=DailyProgressLog.Status.REJECTED,
            needs_review=False,
        )

    def test_weighted_progress_excludes_unapproved_and_calculates_variance(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('projects:analytics'))
        self.assertEqual(resp.status_code, 200)

        # Weight-aware calculation: (80*100 + 20*0) / 100 = 80.0% (NOT blind 50.0%!)
        self.assertEqual(resp.context['overall_planned_progress'], 100.0)
        self.assertEqual(resp.context['overall_actual_progress'], 80.0)
        self.assertEqual(resp.context['overall_variance'], -20.0)
        self.assertEqual(resp.context['delayed_activity_count'], 1)
        self.assertEqual(resp.context['completed_activity_count'], 1)

        self.assertContains(resp, 'Project Progress Analytics')
        self.assertContains(resp, 'analyticsLineChart')
        self.assertContains(resp, 'activityStatusDonut')
        self.assertContains(resp, 'MEP Finishes')

        chart_data = resp.context['analytics_chart_payload']
        self.assertTrue(len(chart_data['timeLabels']) >= 2)
        self.assertEqual(chart_data['timeActual'][-1], 80.0)

        # Cannot approve a log while needs_review=True
        blocked_approve = self.client.post(
            reverse(
                'projects:progress_log_status',
                kwargs={'pk': self.project.pk, 'log_pk': self.pending_light_log.pk},
            ),
            {'decision': DailyProgressLog.Status.APPROVED},
        )
        self.assertRedirects(blocked_approve, reverse('projects:analytics'))
        self.pending_light_log.refresh_from_db()
        self.assertEqual(self.pending_light_log.status, DailyProgressLog.Status.SUBMITTED)

    def test_analytics_csv_export_returns_database_report(self):
        self.client.force_login(self.admin)
        csv_resp = self.client.get(reverse('projects:analytics_export_csv'))
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn('text/csv', csv_resp['Content-Type'])
        self.assertIn('infratrack_progress_report.csv', csv_resp['Content-Disposition'])
        body = csv_resp.content.decode('utf-8')
        self.assertIn('Weighted Tower', body)
        self.assertIn('WGT-A001', body)
        self.assertIn('80.0', body)


class SupervisorDashboardTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraSup!2026'

        self.admin = User.objects.create_user(
            username='sup_dash_admin',
            email='sup_dash_admin@infratrack.local',
            password=self.password,
            role=User.Role.ADMIN,
        )
        self.sup_one = User.objects.create_user(
            username='sup_alpha',
            email='sup_alpha@infratrack.local',
            password=self.password,
            first_name='Arjun',
            last_name='Site',
            role=User.Role.SITE_SUPERVISOR,
        )
        self.sup_two = User.objects.create_user(
            username='sup_beta',
            email='sup_beta@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )

        self.assigned_project = Project.objects.create(
            name='Skyline Tower',
            code='SUP-101',
            location='Zone A',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=15),
            end_date=self.today + timedelta(days=30),
            manager=self.admin,
            created_by=self.admin,
        )
        self.assigned_project.supervisors.add(self.sup_one)

        self.unassigned_project = Project.objects.create(
            name='Secret Tunnel',
            code='SUP-999',
            location='Zone Z',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=10),
            end_date=self.today + timedelta(days=20),
            manager=self.admin,
            created_by=self.admin,
        )
        self.unassigned_project.supervisors.add(self.sup_two)

        # Today's active activity on assigned project
        self.today_act = ScheduleActivity.objects.create(
            project=self.assigned_project,
            activity_id='SUP-A001',
            name='Column Concrete Pour',
            planned_start=self.today - timedelta(days=2),
            planned_end=self.today + timedelta(days=4),
            planned_quantity=Decimal('100.00'),
            unit='m3',
            weight=Decimal('60.00'),
        )
        # Future activity (not active today)
        self.future_act = ScheduleActivity.objects.create(
            project=self.assigned_project,
            activity_id='SUP-A002',
            name='Roof Waterproofing',
            planned_start=self.today + timedelta(days=10),
            planned_end=self.today + timedelta(days=20),
            planned_quantity=Decimal('100.00'),
            unit='sqm',
            weight=Decimal('40.00'),
        )
        # Activity on unassigned project (must NEVER appear for sup_one)
        self.other_act = ScheduleActivity.objects.create(
            project=self.unassigned_project,
            activity_id='SEC-A001',
            name='Tunnel Boring',
            planned_start=self.today - timedelta(days=1),
            planned_end=self.today + timedelta(days=5),
            weight=Decimal('100.00'),
        )

        DailyProgressLog.objects.create(
            project=self.assigned_project,
            activity=self.today_act,
            submitted_by=self.sup_one,
            report_date=self.today,
            quantity_completed=Decimal('25.00'),
            status=DailyProgressLog.Status.SUBMITTED,
        )
        DailyProgressLog.objects.create(
            project=self.unassigned_project,
            activity=self.other_act,
            submitted_by=self.sup_two,
            report_date=self.today,
            quantity_completed=Decimal('15.00'),
            status=DailyProgressLog.Status.SUBMITTED,
        )

        ActivityNotification.objects.create(
            project=self.assigned_project,
            actor=self.admin,
            category=ActivityNotification.Category.SCHEDULE,
            title='Column Pour deadline approaching',
        )
        ActivityNotification.objects.create(
            project=self.unassigned_project,
            actor=self.admin,
            category=ActivityNotification.Category.ALERT,
            title='Confidential Tunnel Alert',
        )

    def test_supervisor_dashboard_shows_only_assigned_data(self):
        self.client.force_login(self.sup_one)
        resp = self.client.get(reverse('dashboard:supervisor_dashboard'))
        self.assertEqual(resp.status_code, 200)

        self.assertContains(resp, 'Site Supervisor Dashboard')
        self.assertContains(resp, reverse('projects:submit_progress'))
        self.assertContains(resp, reverse('projects:upload_documents'))
        self.assertContains(resp, reverse('projects:submission_history'))

        # Assigned project, today's activity, pending submission, and notification appear
        self.assertContains(resp, 'Skyline Tower')
        self.assertContains(resp, 'Column Concrete Pour')
        self.assertContains(resp, 'Column Pour deadline approaching')

        # Future activity & unauthorized project data must NOT appear
        self.assertNotContains(resp, 'Roof Waterproofing')
        self.assertNotContains(resp, 'Secret Tunnel')
        self.assertNotContains(resp, 'Tunnel Boring')
        self.assertNotContains(resp, 'Confidential Tunnel Alert')

        self.assertEqual(resp.context['assigned_project_count'], 1)
        self.assertEqual(resp.context['pending_count'], 1)

    def test_supervisor_cannot_access_or_mutate_unauthorized_projects(self):
        self.client.force_login(self.sup_one)

        # Cannot open unassigned project's detail page (404 via for_user scoping)
        self.assertEqual(
            self.client.get(
                reverse('projects:project_detail', kwargs={'pk': self.unassigned_project.pk})
            ).status_code,
            404,
        )
        # Can open assigned project's schedule detail page
        self.assertEqual(
            self.client.get(
                reverse('projects:project_detail', kwargs={'pk': self.assigned_project.pk})
            ).status_code,
            200,
        )
        # Cannot edit assigned or unassigned projects or activities
        edit_resp = self.client.get(
            reverse('projects:project_edit', kwargs={'pk': self.assigned_project.pk})
        )
        self.assertRedirects(edit_resp, reverse('dashboard:supervisor_dashboard'))

        # Cannot submit progress for unassigned project via POST
        bad_submit = self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': self.unassigned_project.pk,
                'report_date': self.today.isoformat(),
                'quantity_completed': '10',
            },
        )
        self.assertEqual(bad_submit.status_code, 200)
        self.assertEqual(
            DailyProgressLog.objects.filter(project=self.unassigned_project).count(), 1
        )

    def test_supervisor_submit_progress_and_upload_document_for_assigned_project(self):
        self.client.force_login(self.sup_one)

        # Submit daily progress using intelligent schedule linking via activity ID text
        submit_resp = self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': self.assigned_project.pk,
                'raw_activity_text': 'SUP-A001',
                'report_date': self.today.isoformat(),
                'quantity_completed': '30.00',
                'unit': 'm3',
                'workforce_count': '14',
                'weather_condition': 'Clear',
                'work_description': 'Completed second batch column concrete pour',
                'delay_remarks': 'None',
            },
        )
        self.assertRedirects(submit_resp, reverse('dashboard:supervisor_dashboard'))
        latest_log = DailyProgressLog.objects.filter(
            project=self.assigned_project,
            quantity_completed=Decimal('30.00'),
        ).first()
        self.assertIsNotNone(latest_log)
        self.assertEqual(latest_log.activity, self.today_act)
        self.assertEqual(latest_log.match_method, DailyProgressLog.MatchMethod.EXACT_ID)
        self.assertEqual(latest_log.unit, 'm3')
        self.assertEqual(latest_log.status, DailyProgressLog.Status.SUBMITTED)

        # Upload document evidence for assigned project
        doc_file = SimpleUploadedFile('checklist.txt', b'QC inspection passed', content_type='text/plain')
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                upload_resp = self.client.post(
                    reverse('projects:upload_documents'),
                    {
                        'project': self.assigned_project.pk,
                        'activity': self.today_act.pk,
                        'title': 'Column Rebar Inspection',
                        'document_type': ProjectDocument.DocumentType.INSPECTION,
                        'file': doc_file,
                        'notes': 'Verified stirrup spacing',
                    },
                )
                self.assertRedirects(upload_resp, reverse('projects:upload_documents'))
                self.assertTrue(
                    ProjectDocument.objects.filter(
                        project=self.assigned_project,
                        title='Column Rebar Inspection',
                        uploaded_by=self.sup_one,
                    ).exists()
                )


class SubmitDailyProgressAndLinkingTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraProg!2026'

        self.pm = User.objects.create_user(
            username='sub_pm',
            email='sub_pm@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
        )
        self.supervisor = User.objects.create_user(
            username='sub_sup',
            email='sub_sup@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        self.project = Project.objects.create(
            name='Skyline Tower',
            code='SDP',
            location='Sector 5',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=10),
            end_date=self.today + timedelta(days=30),
            manager=self.pm,
            created_by=self.pm,
        )
        self.project.supervisors.add(self.supervisor)

        self.act_foundation = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='SDP-A001',
            name='Foundation Excavation & Concrete Pour',
            description='Deep footing excavation and PCC pour',
            planned_start=self.today - timedelta(days=10),
            planned_end=self.today + timedelta(days=10),
            planned_quantity=Decimal('500.00'),
            unit='units',
            weight=Decimal('50.00'),
        )
        self.act_columns = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='SDP-A002',
            name='Column Reinforcement & Shuttering',
            description='Vertical steel cage and formwork erection',
            planned_start=self.today - timedelta(days=5),
            planned_end=self.today + timedelta(days=20),
            planned_quantity=Decimal('200.00'),
            unit='columns',
            weight=Decimal('50.00'),
        )

    def test_manual_submission_with_supporting_photo_saves_progress_and_evidence(self):
        self.client.force_login(self.supervisor)

        img_bytes = io.BytesIO()
        Image.new('RGB', (30, 30), color=(244, 180, 26)).save(img_bytes, format='PNG')
        img_bytes.seek(0)
        photo = SimpleUploadedFile('foundation_pour.png', img_bytes.read(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                resp = self.client.post(
                    reverse('projects:submit_progress'),
                    {
                        'project': self.project.pk,
                        'activity': self.act_foundation.pk,
                        'report_date': self.today.isoformat(),
                        'quantity_completed': '450.00',
                        'unit': 'units',
                        'work_description': 'Work completed as per plan.',
                        'delay_remarks': 'Minor morning crane inspection delay.',
                        'supporting_files': [photo],
                    },
                    follow=True,
                )
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, 'Daily progress submitted successfully')

                log = DailyProgressLog.objects.get(
                    project=self.project,
                    quantity_completed=Decimal('450.00'),
                )
                self.assertEqual(log.activity, self.act_foundation)
                self.assertEqual(log.unit, 'units')
                self.assertEqual(log.work_description, 'Work completed as per plan.')
                self.assertEqual(log.delay_remarks, 'Minor morning crane inspection delay.')
                self.assertEqual(log.match_method, DailyProgressLog.MatchMethod.MANUAL)
                self.assertFalse(log.needs_review)
                self.assertEqual(log.status, DailyProgressLog.Status.SUBMITTED)

                self.assertTrue(
                    ProjectDocument.objects.filter(
                        progress_log=log,
                        project=self.project,
                        activity=self.act_foundation,
                        title='foundation_pour.png',
                    ).exists()
                )

    def test_uncertain_text_match_queues_for_manual_review_and_is_not_auto_approved(self):
        self.client.force_login(self.supervisor)

        resp = self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': self.project.pk,
                'activity': '',
                'raw_activity_text': '',
                'report_date': self.today.isoformat(),
                'quantity_completed': '40.00',
                'unit': 'columns',
                'work_description': 'vertical steel shuttering progress',
                'delay_remarks': 'Waiting on tie-rods',
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'queued for manager review')

        log = DailyProgressLog.objects.get(
            project=self.project,
            quantity_completed=Decimal('40.00'),
        )
        self.assertEqual(log.activity, self.act_columns)
        self.assertTrue(log.needs_review)
        self.assertEqual(log.status, DailyProgressLog.Status.SUBMITTED)
        self.assertGreater(log.match_confidence, 0.0)
        self.assertLess(log.match_confidence, 0.72)

        # Must NOT count as approved actual progress before review & approval
        self.assertEqual(self.project.calculate_actual_progress(), 0.0)


class UploadDocumentsTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraDocs!2026'

        self.pm = User.objects.create_user(
            username='doc_pm',
            email='doc_pm@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
        )
        self.sup_one = User.objects.create_user(
            username='doc_sup1',
            email='doc_sup1@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        self.sup_other = User.objects.create_user(
            username='doc_sup2',
            email='doc_sup2@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        self.project = Project.objects.create(
            name='Skyline Tower',
            code='DOC-1',
            location='Sector 12',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=5),
            end_date=self.today + timedelta(days=25),
            manager=self.pm,
            created_by=self.pm,
        )
        self.project.supervisors.add(self.sup_one)

        self.activity = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='DOC-A001',
            name='Slab Reinforcement',
            planned_start=self.today - timedelta(days=2),
            planned_end=self.today + timedelta(days=8),
            weight=Decimal('100.00'),
        )
        self.progress_log = DailyProgressLog.objects.create(
            project=self.project,
            activity=self.activity,
            submitted_by=self.sup_one,
            report_date=self.today,
            quantity_completed=Decimal('40.00'),
            work_description='Slab rebar tied',
        )

    def test_document_upload_rejects_disallowed_file_types(self):
        self.client.force_login(self.sup_one)
        bad_file = SimpleUploadedFile('payload.exe', b'MZ...', content_type='application/octet-stream')
        resp = self.client.post(
            reverse('projects:upload_documents'),
            {
                'project': self.project.pk,
                'document_type': ProjectDocument.DocumentType.SITE_REPORT,
                'title': 'Bad Executable',
                'file': bad_file,
                'notes': 'Should fail validation',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Unsupported file type')
        self.assertEqual(ProjectDocument.objects.count(), 0)

    def test_upload_list_authorized_download_and_safe_delete(self):
        self.client.force_login(self.sup_one)
        report_file = SimpleUploadedFile(
            'weekly_site_report.pdf',
            b'%PDF-1.4 sample content',
            content_type='application/pdf',
        )

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                upload_resp = self.client.post(
                    reverse('projects:upload_documents'),
                    {
                        'project': self.project.pk,
                        'activity': self.activity.pk,
                        'progress_log': self.progress_log.pk,
                        'title': 'Weekly Site Report',
                        'document_type': ProjectDocument.DocumentType.SITE_REPORT,
                        'file': report_file,
                        'notes': 'Weekly site report with photos.',
                    },
                    follow=True,
                )
                self.assertEqual(upload_resp.status_code, 200)
                self.assertContains(upload_resp, 'Weekly Site Report')
                self.assertContains(upload_resp, 'weekly_site_report.pdf')

                doc = ProjectDocument.objects.get(title='Weekly Site Report')
                self.assertEqual(doc.progress_log, self.progress_log)

                # Appears on Project Details
                detail_resp = self.client.get(
                    reverse('projects:project_detail', kwargs={'pk': self.project.pk})
                )
                self.assertContains(detail_resp, 'Weekly Site Report')

                # Authorized uploader can download
                dl_resp = self.client.get(
                    reverse('projects:document_download', kwargs={'doc_pk': doc.pk})
                )
                self.assertEqual(dl_resp.status_code, 200)
                self.assertIn('weekly_site_report.pdf', dl_resp['Content-Disposition'])
                dl_resp.close()

                # Unauthorized supervisor cannot download or delete
                self.client.force_login(self.sup_other)
                self.assertEqual(
                    self.client.get(
                        reverse('projects:document_download', kwargs={'doc_pk': doc.pk})
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    self.client.post(
                        reverse('projects:document_delete', kwargs={'doc_pk': doc.pk})
                    ).status_code,
                    404,
                )
                self.assertTrue(ProjectDocument.objects.filter(pk=doc.pk).exists())

                # Uploader can safely delete via POST (GET does not delete)
                self.client.force_login(self.sup_one)
                del_url = reverse('projects:document_delete', kwargs={'doc_pk': doc.pk})
                self.assertEqual(self.client.get(del_url).status_code, 200)
                self.assertTrue(ProjectDocument.objects.filter(pk=doc.pk).exists())

                self.client.post(del_url)
                self.assertFalse(ProjectDocument.objects.filter(pk=doc.pk).exists())


class NotificationsAndActivityHistoryTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraNotif!2026'

        self.admin = User.objects.create_user(
            username='notif_admin',
            email='notif_admin@infratrack.local',
            password=self.password,
            role=User.Role.ADMIN,
        )
        self.pm_one = User.objects.create_user(
            username='notif_pm1',
            email='notif_pm1@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
        )
        self.sup_one = User.objects.create_user(
            username='notif_sup1',
            email='notif_sup1@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        self.sup_other = User.objects.create_user(
            username='notif_sup2',
            email='notif_sup2@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )

        self.project = Project.objects.create(
            name='Skyline Tower',
            code='NTF-1',
            location='Downtown',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=10),
            end_date=self.today + timedelta(days=30),
            manager=self.pm_one,
            created_by=self.admin,
        )
        self.project.supervisors.add(self.sup_one)

        self.other_project = Project.objects.create(
            name='Metro Bridge',
            code='NTF-2',
            location='East',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=10),
            end_date=self.today + timedelta(days=30),
            manager=self.admin,
            created_by=self.admin,
        )
        self.other_project.supervisors.add(self.sup_other)

        self.activity = ScheduleActivity.objects.create(
            project=self.project,
            activity_id='NTF-A001',
            name='Foundation Slab',
            planned_start=self.today - timedelta(days=5),
            planned_end=self.today + timedelta(days=10),
            weight=Decimal('100.00'),
        )
        self.log = DailyProgressLog.objects.create(
            project=self.project,
            activity=self.activity,
            submitted_by=self.sup_one,
            report_date=self.today,
            quantity_completed=Decimal('50.00'),
            work_description='Slab concrete poured',
        )

        # Broadcast notification for self.project (visible to admin, pm_one, sup_one — NOT sup_other)
        self.shared_notif = ActivityNotification.objects.create(
            project=self.project,
            activity=self.activity,
            progress_log=self.log,
            actor=self.sup_one,
            category=ActivityNotification.Category.PROGRESS,
            title='New progress submitted for Skyline Tower',
            message='Submitted 50 units on Foundation Slab.',
        )
        # Private notification for sup_other (must NOT appear for sup_one or pm_one)
        self.other_notif = ActivityNotification.objects.create(
            project=self.other_project,
            actor=self.admin,
            recipient=self.sup_other,
            category=ActivityNotification.Category.ALERT,
            title='Metro Bridge Delay Alert',
            message='Private supervisor alert.',
        )

    def test_notifications_scoping_filters_links_and_per_user_read_state(self):
        # sup_one sees shared_notif with link to progress record, NOT other_notif
        self.client.force_login(self.sup_one)
        resp = self.client.get(reverse('projects:notifications'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'New progress submitted for Skyline Tower')
        self.assertContains(resp, 'View Progress')
        self.assertNotContains(resp, 'Metro Bridge Delay Alert')
        self.assertEqual(resp.context['unread_notification_count'], 1)

        # Category & read_status filters
        filtered_miss = self.client.get(
            reverse('projects:notifications'),
            {'category': ActivityNotification.Category.REPORT},
        )
        self.assertContains(filtered_miss, 'No notifications found')

        filtered_hit = self.client.get(
            reverse('projects:notifications'),
            {'category': ActivityNotification.Category.PROGRESS, 'read_status': 'unread'},
        )
        self.assertContains(filtered_hit, 'New progress submitted for Skyline Tower')

        # sup_one marks single notification read -> unread becomes 0 for sup_one
        self.client.post(
            reverse(
                'projects:mark_notification_read',
                kwargs={'notif_pk': self.shared_notif.pk},
            )
        )
        after_read = self.client.get(reverse('projects:notifications'))
        self.assertEqual(after_read.context['unread_notification_count'], 0)
        self.assertTrue(
            NotificationReadReceipt.objects.filter(
                notification=self.shared_notif, user=self.sup_one
            ).exists()
        )

        # pm_one still sees shared_notif as UNREAD (per-user read isolation!)
        self.client.force_login(self.pm_one)
        pm_resp = self.client.get(reverse('projects:notifications'))
        self.assertEqual(pm_resp.context['unread_notification_count'], 1)
        self.assertNotContains(pm_resp, 'Metro Bridge Delay Alert')

        # sup_one cannot mark other_notif as read (404)
        self.client.force_login(self.sup_one)
        self.assertEqual(
            self.client.post(
                reverse(
                    'projects:mark_notification_read',
                    kwargs={'notif_pk': self.other_notif.pk},
                )
            ).status_code,
            404,
        )


class DatabaseArchitectureTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.pm = User.objects.create_user(
            username='db_pm',
            email='db_pm@infratrack.local',
            password='DbArchPass!2026',
            role=User.Role.PROJECT_MANAGER,
        )
        self.sup = User.objects.create_user(
            username='db_sup',
            email='db_sup@infratrack.local',
            password='DbArchPass!2026',
            role=User.Role.SITE_SUPERVISOR,
        )

    def test_user_profile_auto_created_and_all_phase2_models_persist(self):
        # UserProfile signal creates profile automatically on User creation
        self.assertTrue(hasattr(self.pm, 'profile'))
        self.pm.profile.organization = 'InfraCorp'
        self.pm.profile.employee_id = 'EMP-101'
        self.pm.profile.save()

        project = Project.objects.create(
            name='Highway Corridor',
            code='DB-101',
            client_organization='National Highways Authority',
            location='NH-48',
            status=Project.Status.ACTIVE,
            start_date=self.today,
            end_date=self.today + timedelta(days=60),
            manager=self.pm,
            created_by=self.pm,
        )

        assignment = ProjectAssignment.objects.create(
            project=project,
            user=self.sup,
            role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
            assigned_by=self.pm,
        )
        self.assertEqual(project.assignments.count(), 1)
        self.assertEqual(assignment.user, self.sup)

        activity = ScheduleActivity.objects.create(
            project=project,
            activity_id='DB-A001',
            name='Subgrade Compaction',
            planned_start=self.today,
            planned_end=self.today + timedelta(days=14),
            planned_quantity=Decimal('500.00'),
            unit='m2',
            weight=Decimal('100.00'),
            assigned_supervisor=self.sup,
            status=ScheduleActivity.ActivityStatus.IN_PROGRESS,
        )

        progress = DailyProgress.objects.create(
            project=project,
            activity=activity,
            suggested_activity=activity,
            submitted_by=self.sup,
            report_date=self.today,
            quantity_completed=Decimal('120.00'),
            unit='m2',
            work_description='Compacted north lane subgrade',
            status=DailyProgressLog.Status.MATCH_SUGGESTED,
        )

        match = ActivityMatch.objects.create(
            progress_log=progress,
            suggested_activity=activity,
            confidence_score=Decimal('0.8850'),
            match_method=DailyProgressLog.MatchMethod.TEXT_HIGH,
            rank=1,
            is_selected=True,
            reason='Matched subgrade compaction keywords',
        )
        self.assertEqual(progress.activity_matches.count(), 1)
        self.assertEqual(match.suggested_activity, activity)

        review = ProgressReview.objects.create(
            progress_log=progress,
            reviewer=self.pm,
            previous_status=DailyProgressLog.Status.MATCH_SUGGESTED,
            new_status=DailyProgressLog.Status.APPROVED,
            assigned_activity=activity,
            remarks='Verified quantities against site photo',
        )
        self.assertEqual(progress.reviews.count(), 1)
        self.assertEqual(review.reviewer, self.pm)

        notif = Notification.objects.create(
            project=project,
            activity=activity,
            progress_log=progress,
            actor=self.pm,
            recipient=self.sup,
            category=ActivityNotification.Category.PROGRESS,
            title='Progress Approved',
        )
        self.assertEqual(notif.recipient, self.sup)

        history = ActivityHistory.objects.create(
            user=self.pm,
            project=project,
            entity_type='DailyProgressLog',
            entity_id=progress.pk,
            action=ActivityHistory.Action.APPROVE,
            summary='Approved 120 m2 subgrade compaction',
            metadata={'quantity': '120.00'},
        )
        self.assertEqual(project.history_entries.count(), 1)
        self.assertEqual(history.metadata['quantity'], '120.00')

    def test_database_constraints_enforce_date_and_uniqueness_rules(self):
        project = Project.objects.create(
            name='Constraint Bridge',
            code='CON-1',
            start_date=self.today,
            end_date=self.today + timedelta(days=30),
        )
        ProjectAssignment.objects.create(
            project=project,
            user=self.sup,
            role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
        )

        # Duplicate ProjectAssignment for same project+user+role violates UniqueConstraint
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ProjectAssignment.objects.create(
                    project=project,
                    user=self.sup,
                    role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
                )

        # Project with end_date < start_date violates CheckConstraint
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Project.objects.create(
                    name='Invalid Dates',
                    code='CON-BAD',
                    start_date=self.today,
                    end_date=self.today - timedelta(days=1),
                )

        # ScheduleActivity with planned_end < planned_start violates CheckConstraint
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ScheduleActivity.objects.create(
                    project=project,
                    activity_id='CON-A1',
                    name='Invalid Activity',
                    planned_start=self.today,
                    planned_end=self.today - timedelta(days=2),
                )


class Phase3And4IntegrationTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.password = 'InfraP34!2026'

        self.admin = User.objects.create_user(
            username='p34_admin',
            email='p34_admin@infratrack.local',
            password=self.password,
            role=User.Role.ADMIN,
        )
        self.pm_one = User.objects.create_user(
            username='p34_pm1',
            email='p34_pm1@infratrack.local',
            password=self.password,
            first_name='Rohan',
            last_name='PM',
            role=User.Role.PROJECT_MANAGER,
        )
        self.pm_two = User.objects.create_user(
            username='p34_pm2',
            email='p34_pm2@infratrack.local',
            password=self.password,
            role=User.Role.PROJECT_MANAGER,
        )
        self.sup_one = User.objects.create_user(
            username='p34_sup1',
            email='p34_sup1@infratrack.local',
            password=self.password,
            first_name='Ananya',
            last_name='Site',
            role=User.Role.SITE_SUPERVISOR,
        )
        self.sup_two = User.objects.create_user(
            username='p34_sup2',
            email='p34_sup2@infratrack.local',
            password=self.password,
            first_name='Kabir',
            last_name='Field',
            role=User.Role.SITE_SUPERVISOR,
        )
        self.sup_outside = User.objects.create_user(
            username='p34_sup_out',
            email='p34_sup_out@infratrack.local',
            password=self.password,
            first_name='Outside',
            last_name='User',
            role=User.Role.SITE_SUPERVISOR,
        )

    def test_client_organization_and_project_assignment_lifecycle(self):
        self.client.force_login(self.pm_one)

        # Create project with client_organization and two supervisors
        create_resp = self.client.post(
            reverse('projects:project_create'),
            {
                'code': 'P34-101',
                'name': 'Metro Line 4',
                'client_organization': 'Delhi Metro Rail Corp',
                'location': 'Corridor West',
                'status': Project.Status.ACTIVE,
                'start_date': self.today.isoformat(),
                'end_date': (self.today + timedelta(days=90)).isoformat(),
                'budget': '50000000.00',
                'manager': self.pm_one.pk,
                'supervisors': [self.sup_one.pk, self.sup_two.pk],
                'description': 'Elevated metro viaduct package',
            },
        )
        project = Project.objects.get(code='P34-101')
        self.assertRedirects(
            create_resp,
            reverse('projects:project_detail', kwargs={'pk': project.pk}),
        )
        self.assertEqual(project.client_organization, 'Delhi Metro Rail Corp')

        # ProjectAssignment rows created cleanly for manager + 2 supervisors
        self.assertTrue(
            ProjectAssignment.objects.filter(
                project=project,
                user=self.pm_one,
                role_on_project=ProjectAssignment.ProjectRole.MANAGER,
                is_active=True,
            ).exists()
        )
        self.assertEqual(
            ProjectAssignment.objects.filter(
                project=project,
                role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
                is_active=True,
            ).count(),
            2,
        )

        # Details page shows client_organization and assigned supervisors
        detail_resp = self.client.get(
            reverse('projects:project_detail', kwargs={'pk': project.pk})
        )
        self.assertContains(detail_resp, 'Delhi Metro Rail Corp')
        self.assertContains(detail_resp, 'Ananya Site')
        self.assertContains(detail_resp, 'Kabir Field')

        # Edit project: remove sup_two, keep sup_one, update client_organization
        edit_resp = self.client.post(
            reverse('projects:project_edit', kwargs={'pk': project.pk}),
            {
                'code': 'P34-101',
                'name': 'Metro Line 4',
                'client_organization': 'DMRC Phase IV',
                'location': 'Corridor West',
                'status': Project.Status.ACTIVE,
                'start_date': project.start_date.isoformat(),
                'end_date': project.end_date.isoformat(),
                'budget': '50000000.00',
                'manager': self.pm_one.pk,
                'supervisors': [self.sup_one.pk],
                'description': 'Updated client org',
            },
        )
        self.assertRedirects(edit_resp, reverse('projects:project_list'))
        project.refresh_from_db()
        self.assertEqual(project.client_organization, 'DMRC Phase IV')

        # Removed supervisor assignment is deactivated safely (not duplicated or deleted)
        sup_two_assign = ProjectAssignment.objects.get(
            project=project,
            user=self.sup_two,
            role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
        )
        self.assertFalse(sup_two_assign.is_active)
        self.assertEqual(
            ProjectAssignment.objects.filter(
                project=project,
                user=self.sup_one,
                role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
            ).count(),
            1,
        )

        # Removed supervisor immediately loses access to the project
        self.client.force_login(self.sup_two)
        self.assertEqual(
            self.client.get(
                reverse('projects:project_detail', kwargs={'pk': project.pk})
            ).status_code,
            404,
        )

        # Re-adding sup_two reactivates the existing assignment without duplicating
        self.client.force_login(self.pm_one)
        self.client.post(
            reverse('projects:project_edit', kwargs={'pk': project.pk}),
            {
                'code': 'P34-101',
                'name': 'Metro Line 4',
                'client_organization': 'DMRC Phase IV',
                'location': 'Corridor West',
                'status': Project.Status.ACTIVE,
                'start_date': project.start_date.isoformat(),
                'end_date': project.end_date.isoformat(),
                'budget': '50000000.00',
                'manager': self.pm_one.pk,
                'supervisors': [self.sup_one.pk, self.sup_two.pk],
                'description': 'Reassigned sup_two',
            },
        )
        sup_two_assign.refresh_from_db()
        self.assertTrue(sup_two_assign.is_active)
        self.assertEqual(
            ProjectAssignment.objects.filter(
                project=project,
                user=self.sup_two,
                role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
            ).count(),
            1,
        )

    def test_schedule_activity_supervisor_assignment_date_validation_and_visibility(self):
        project = Project.objects.create(
            name='Bridge Span',
            code='BRG-1',
            client_organization='State PWD',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=5),
            end_date=self.today + timedelta(days=30),
            manager=self.pm_one,
            created_by=self.admin,
        )
        project.supervisors.add(self.sup_one, self.sup_two)
        from projects.services import sync_project_assignments

        sync_project_assignments(project, acting_user=self.admin)

        self.client.force_login(self.pm_one)

        # Cannot assign an unassigned supervisor (sup_outside)
        bad_sup_resp = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': project.pk}),
            {
                'activity_id': 'BRG-A01',
                'name': 'Pier Cap Pour',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=5)).isoformat(),
                'weight': '50',
                'assigned_supervisor': self.sup_outside.pk,
            },
        )
        self.assertEqual(bad_sup_resp.status_code, 200)
        self.assertFalse(ScheduleActivity.objects.filter(activity_id='BRG-A01').exists())

        # Cannot create activity exceeding project end_date
        bad_date_resp = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': project.pk}),
            {
                'activity_id': 'BRG-A02',
                'name': 'Deck Slab',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=45)).isoformat(),
                'weight': '50',
                'assigned_supervisor': self.sup_one.pk,
            },
        )
        self.assertEqual(bad_date_resp.status_code, 200)
        self.assertContains(bad_date_resp, 'cannot exceed project end date')

        # Create act_sup1 assigned to sup_one, and act_sup2 assigned to sup_two
        self.client.post(
            reverse('projects:activity_create', kwargs={'pk': project.pk}),
            {
                'activity_id': 'BRG-S1',
                'name': 'North Pier Rebar',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=10)).isoformat(),
                'planned_quantity': '100',
                'unit': 'tons',
                'weight': '50',
                'assigned_supervisor': self.sup_one.pk,
            },
        )
        self.client.post(
            reverse('projects:activity_create', kwargs={'pk': project.pk}),
            {
                'activity_id': 'BRG-S2',
                'name': 'South Abutment Piling',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=10)).isoformat(),
                'planned_quantity': '100',
                'unit': 'piles',
                'weight': '50',
                'assigned_supervisor': self.sup_two.pk,
            },
        )
        act_sup1 = ScheduleActivity.objects.get(activity_id='BRG-S1')
        act_sup2 = ScheduleActivity.objects.get(activity_id='BRG-S2')

        # Project details shows assigned supervisors on schedule table for PM
        pm_detail = self.client.get(reverse('projects:project_detail', kwargs={'pk': project.pk}))
        self.assertContains(pm_detail, 'Ananya Site')
        self.assertContains(pm_detail, 'Kabir Field')

        # Supervisor One sees ONLY act_sup1 (not act_sup2) across detail, dashboard, and submit form
        self.client.force_login(self.sup_one)
        sup_detail = self.client.get(reverse('projects:project_detail', kwargs={'pk': project.pk}))
        self.assertEqual(sup_detail.status_code, 200)
        self.assertContains(sup_detail, 'North Pier Rebar')
        self.assertNotContains(sup_detail, 'South Abutment Piling')

        sup_dash = self.client.get(reverse('dashboard:supervisor_dashboard'))
        self.assertContains(sup_dash, 'North Pier Rebar')
        self.assertNotContains(sup_dash, 'South Abutment Piling')

        # Supervisor One cannot manually access activity create/edit/delete URLs or submit for act_sup2
        for url in (
            reverse('projects:activity_create', kwargs={'pk': project.pk}),
            reverse('projects:activity_edit', kwargs={'pk': project.pk, 'act_pk': act_sup1.pk}),
            reverse('projects:activity_delete', kwargs={'pk': project.pk, 'act_pk': act_sup1.pk}),
        ):
            self.assertRedirects(self.client.get(url), reverse('dashboard:supervisor_dashboard'))

        bad_prog = self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': project.pk,
                'activity': act_sup2.pk,
                'report_date': self.today.isoformat(),
                'quantity_completed': '10',
                'work_description': 'Attempted update on other supervisor activity',
            },
        )
        self.assertEqual(bad_prog.status_code, 200)
        self.assertEqual(DailyProgressLog.objects.filter(activity=act_sup2).count(), 0)

        # PM Two cannot manually access PM One's project or activity URLs
        self.client.force_login(self.pm_two)
        self.assertEqual(
            self.client.get(
                reverse('projects:activity_edit', kwargs={'pk': project.pk, 'act_pk': act_sup1.pk})
            ).status_code,
            404,
        )


class ExtendedProjectAndScheduleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.password = 'ProjExt!2026'
        cls.admin = User.objects.create_user(
            username='pe_admin',
            email='pe_admin@infratrack.local',
            password=cls.password,
            role=User.Role.ADMIN,
        )
        cls.pm = User.objects.create_user(
            username='pe_pm',
            email='pe_pm@infratrack.local',
            password=cls.password,
            role=User.Role.PROJECT_MANAGER,
        )
        cls.pm_other = User.objects.create_user(
            username='pe_pm_other',
            email='pe_pm_other@infratrack.local',
            password=cls.password,
            role=User.Role.PROJECT_MANAGER,
        )
        cls.sup = User.objects.create_user(
            username='pe_sup',
            email='pe_sup@infratrack.local',
            password=cls.password,
            role=User.Role.SITE_SUPERVISOR,
        )

    def test_project_list_pagination_eight_per_page(self):
        for idx in range(10):
            Project.objects.create(
                name=f'Paged Tower {idx:02d}',
                code=f'PGT-{idx:02d}',
                location='Delhi',
                start_date=self.today,
                end_date=self.today + timedelta(days=30),
                manager=self.pm,
                created_by=self.pm,
            )
        self.client.force_login(self.pm)
        p1 = self.client.get(reverse('projects:project_list'))
        p2 = self.client.get(reverse('projects:project_list'), {'page': '2'})
        self.assertEqual(len(p1.context['project_rows']), 8)
        self.assertEqual(len(p2.context['project_rows']), 2)

    def test_project_list_filters_by_status_location_health_and_sort(self):
        Project.objects.create(
            name='Alpha Hub',
            code='FLT-01',
            location='Pune',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=20),
            end_date=self.today - timedelta(days=1),
            manager=self.pm,
            created_by=self.pm,
        )
        Project.objects.create(
            name='Beta Depot',
            code='FLT-02',
            location='Chennai',
            status=Project.Status.COMPLETED,
            start_date=self.today - timedelta(days=20),
            end_date=self.today - timedelta(days=2),
            manager=self.pm,
            created_by=self.pm,
        )
        self.client.force_login(self.pm)
        resp = self.client.get(
            reverse('projects:project_list'),
            {'status': Project.Status.ACTIVE, 'location': 'Pune', 'health': 'Delayed', 'sort': 'name'},
        )
        self.assertEqual(resp.context['total_matching'], 1)
        self.assertEqual(resp.context['project_rows'][0]['project'].code, 'FLT-01')

    def test_project_form_rejects_duplicate_case_insensitive_code(self):
        Project.objects.create(
            name='Existing Code Project',
            code='DUP-100',
            start_date=self.today,
            end_date=self.today + timedelta(days=15),
            manager=self.pm,
        )
        self.client.force_login(self.pm)
        resp = self.client.post(
            reverse('projects:project_create'),
            {
                'code': 'dup-100',
                'name': 'Second Project',
                'status': Project.Status.ACTIVE,
                'start_date': self.today.isoformat(),
                'end_date': (self.today + timedelta(days=10)).isoformat(),
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'already exists')

    def test_project_form_rejects_negative_budget_and_invalid_dates(self):
        self.client.force_login(self.pm)
        resp = self.client.post(
            reverse('projects:project_create'),
            {
                'code': 'NEG-1',
                'name': 'Negative Budget Tower',
                'status': Project.Status.ACTIVE,
                'start_date': self.today.isoformat(),
                'end_date': (self.today - timedelta(days=5)).isoformat(),
                'budget': '-100.00',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Budget cannot be negative')
        self.assertContains(resp, 'Expected completion date must be on or after the start date')

    def test_project_edit_and_delete_permissions_for_creator_vs_assigned_pm(self):
        proj = Project.objects.create(
            name='Managed By PM',
            code='PERM-1',
            start_date=self.today,
            end_date=self.today + timedelta(days=15),
            manager=self.pm,
            created_by=self.admin,
        )
        # Assigned PM (not creator) can edit, but cannot delete
        self.client.force_login(self.pm)
        self.assertEqual(self.client.get(reverse('projects:project_edit', kwargs={'pk': proj.pk})).status_code, 200)
        del_resp = self.client.post(reverse('projects:project_delete', kwargs={'pk': proj.pk}))
        self.assertRedirects(del_resp, reverse('projects:project_list'))
        self.assertTrue(Project.objects.filter(pk=proj.pk).exists())

        # Unrelated PM gets 404
        self.client.force_login(self.pm_other)
        self.assertEqual(self.client.get(reverse('projects:project_detail', kwargs={'pk': proj.pk})).status_code, 404)

    def test_project_delete_get_shows_confirm_and_post_deletes(self):
        proj = Project.objects.create(
            name='Deletable Project',
            code='DEL-1',
            start_date=self.today,
            end_date=self.today + timedelta(days=15),
            manager=self.pm,
            created_by=self.pm,
        )
        self.client.force_login(self.pm)
        url = reverse('projects:project_delete', kwargs={'pk': proj.pk})
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Project.objects.filter(pk=proj.pk).exists())

        post_resp = self.client.post(url)
        self.assertRedirects(post_resp, reverse('projects:project_list'))
        self.assertFalse(Project.objects.filter(pk=proj.pk).exists())
        self.assertTrue(
            ActivityHistory.objects.filter(entity_type='Project', action=ActivityHistory.Action.DELETE).exists()
        )

    def test_project_detail_tabs_overview_schedule_progress(self):
        proj = Project.objects.create(
            name='Tabbed Project',
            code='TAB-1',
            description='Detailed bridge scope',
            start_date=self.today,
            end_date=self.today + timedelta(days=15),
            manager=self.pm,
        )
        self.client.force_login(self.pm)
        url = reverse('projects:project_detail', kwargs={'pk': proj.pk})
        self.assertContains(self.client.get(f'{url}?tab=overview'), 'Detailed bridge scope')
        self.assertContains(self.client.get(f'{url}?tab=schedule'), 'Construction Schedule')
        self.assertContains(self.client.get(f'{url}?tab=progress'), 'Daily Progress Records')

    def test_schedule_activity_auto_generates_unique_id(self):
        proj = Project.objects.create(
            name='Auto ID Tower',
            code='AUT',
            start_date=self.today,
            end_date=self.today + timedelta(days=15),
            manager=self.pm,
        )
        self.client.force_login(self.pm)
        self.client.post(
            reverse('projects:activity_create', kwargs={'pk': proj.pk}),
            {
                'name': 'Excavation Phase 1',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=5)).isoformat(),
                'weight': '50',
            },
        )
        act = ScheduleActivity.objects.get(project=proj, name='Excavation Phase 1')
        self.assertEqual(act.activity_id, 'AUT-A001')

    def test_schedule_activity_rejects_duplicate_activity_id(self):
        proj = Project.objects.create(
            name='Dup Act Project',
            code='DAP',
            start_date=self.today,
            end_date=self.today + timedelta(days=20),
            manager=self.pm,
        )
        ScheduleActivity.objects.create(
            project=proj,
            activity_id='DAP-A001',
            name='First Task',
            planned_start=self.today,
            planned_end=self.today + timedelta(days=5),
        )
        self.client.force_login(self.pm)
        resp = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': proj.pk}),
            {
                'activity_id': 'dap-a001',
                'name': 'Second Task',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=5)).isoformat(),
                'weight': '20',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'already in use')

    def test_schedule_activity_rejects_non_positive_weight_and_negative_qty(self):
        proj = Project.objects.create(
            name='Weight Check',
            code='WTC',
            start_date=self.today,
            end_date=self.today + timedelta(days=20),
            manager=self.pm,
        )
        self.client.force_login(self.pm)
        resp = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': proj.pk}),
            {
                'name': 'Invalid Weight Act',
                'planned_start': self.today.isoformat(),
                'planned_end': (self.today + timedelta(days=5)).isoformat(),
                'planned_quantity': '-5',
                'weight': '0',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'weight must be greater than zero')
        self.assertContains(resp, 'Planned quantity cannot be negative')

    def test_schedule_activity_rejects_start_before_project_start(self):
        proj = Project.objects.create(
            name='Date Bounds',
            code='DBN',
            start_date=self.today,
            end_date=self.today + timedelta(days=20),
            manager=self.pm,
        )
        self.client.force_login(self.pm)
        resp = self.client.post(
            reverse('projects:activity_create', kwargs={'pk': proj.pk}),
            {
                'name': 'Early Activity',
                'planned_start': (self.today - timedelta(days=2)).isoformat(),
                'planned_end': (self.today + timedelta(days=3)).isoformat(),
                'weight': '25',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'cannot precede project start date')

    def test_schedule_activity_planned_percent_before_during_after_window(self):
        proj = Project.objects.create(
            name='Percent Math',
            code='PCM',
            start_date=self.today,
            end_date=self.today + timedelta(days=30),
        )
        act = ScheduleActivity.objects.create(
            project=proj,
            activity_id='PCM-1',
            name='Mid Window',
            planned_start=self.today,
            planned_end=self.today + timedelta(days=9),  # 10 inclusive days
        )
        self.assertEqual(act.planned_percent_at(self.today - timedelta(days=1)), 0.0)
        self.assertAlmostEqual(act.planned_percent_at(self.today + timedelta(days=4)), 50.0)
        self.assertEqual(act.planned_percent_at(self.today + timedelta(days=9)), 100.0)

    def test_schedule_activity_status_transitions_not_started_in_progress_completed_delayed(self):
        proj = Project.objects.create(
            name='Status Transitions',
            code='STT',
            start_date=self.today - timedelta(days=20),
            end_date=self.today + timedelta(days=40),
        )
        future_act = ScheduleActivity.objects.create(
            project=proj,
            activity_id='STT-1',
            name='Future Act',
            planned_start=self.today + timedelta(days=5),
            planned_end=self.today + timedelta(days=15),
        )
        self.assertEqual(future_act.get_activity_status(as_of_date=self.today), 'Not Started')

        active_act = ScheduleActivity.objects.create(
            project=proj,
            activity_id='STT-2',
            name='Started Today Act',
            planned_start=self.today,
            planned_end=self.today + timedelta(days=99),  # planned today = 1% -> gap < 5%
            planned_quantity=Decimal('100.00'),
        )
        self.assertEqual(active_act.get_activity_status(as_of_date=self.today), 'In Progress')

        DailyProgressLog.objects.create(
            project=proj,
            activity=active_act,
            report_date=self.today,
            quantity_completed=Decimal('100.00'),
            status=DailyProgressLog.Status.APPROVED,
            needs_review=False,
        )
        self.assertEqual(active_act.get_activity_status(as_of_date=self.today), 'Completed')

        late_act = ScheduleActivity.objects.create(
            project=proj,
            activity_id='STT-3',
            name='Late Act',
            planned_start=self.today - timedelta(days=10),
            planned_end=self.today - timedelta(days=1),
        )
        self.assertEqual(late_act.get_activity_status(as_of_date=self.today), 'Delayed')

    def test_emit_approaching_deadline_alerts_deduplicates_alerts(self):
        from projects.services import emit_approaching_deadline_alerts

        proj = Project.objects.create(
            name='Due Soon Culvert',
            code='DUE-1',
            status=Project.Status.ACTIVE,
            start_date=self.today - timedelta(days=10),
            end_date=self.today + timedelta(days=3),
            manager=self.pm,
        )
        first = emit_approaching_deadline_alerts(Project.objects.filter(pk=proj.pk), days_ahead=7)
        second = emit_approaching_deadline_alerts(Project.objects.filter(pk=proj.pk), days_ahead=7)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 0)
        self.assertEqual(
            ActivityNotification.objects.filter(
                project=proj, category=ActivityNotification.Category.ALERT
            ).count(),
            1,
        )


class IntelligentLinkingAndRuntimeAuditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.password = 'LinkAudit!2026'
        cls.pm = User.objects.create_user(
            username='la_pm',
            email='la_pm@infratrack.local',
            password=cls.password,
            role=User.Role.PROJECT_MANAGER,
        )
        cls.sup = User.objects.create_user(
            username='la_sup',
            email='la_sup@infratrack.local',
            password=cls.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        cls.project = Project.objects.create(
            name='Metro Viaduct',
            code='MVD',
            status=Project.Status.ACTIVE,
            start_date=cls.today - timedelta(days=5),
            end_date=cls.today + timedelta(days=45),
            manager=cls.pm,
            created_by=cls.pm,
        )
        cls.project.supervisors.add(cls.sup)
        from projects.services import sync_project_assignments

        sync_project_assignments(cls.project, acting_user=cls.pm)

        cls.act_piling = ScheduleActivity.objects.create(
            project=cls.project,
            activity_id='MVD-A001',
            wbs_code='WBS-1.1',
            name='Foundation Piling',
            description='Deep bore pile drilling and concrete pour',
            planned_start=cls.today,
            planned_end=cls.today + timedelta(days=15),
            planned_quantity=Decimal('100.00'),
            unit='piles',
            weight=Decimal('50.00'),
            assigned_supervisor=cls.sup,
        )
        cls.act_girder = ScheduleActivity.objects.create(
            project=cls.project,
            activity_id='MVD-A002',
            wbs_code='WBS-1.2',
            name='Precast Girder Launching',
            description='Segmental box girder crane erection',
            planned_start=cls.today + timedelta(days=5),
            planned_end=cls.today + timedelta(days=30),
            planned_quantity=Decimal('20.00'),
            unit='girders',
            weight=Decimal('50.00'),
            assigned_supervisor=cls.sup,
        )

    def test_linking_exact_wbs_code_returns_confidence_one(self):
        from projects.linking import link_progress_to_activity

        res = link_progress_to_activity(self.project, activity_ref='wbs-1.2', raw_text='Completed 2 spans')
        self.assertEqual(res.activity, self.act_girder)
        self.assertEqual(res.confidence, 1.0)
        self.assertEqual(res.method, DailyProgressLog.MatchMethod.EXACT_ID)
        self.assertFalse(res.needs_review)

    def test_linking_exact_id_embedded_in_description_returns_098(self):
        from projects.linking import link_progress_to_activity

        res = link_progress_to_activity(
            self.project, activity_ref='', raw_text='Completed drilling under MVD-A001 today'
        )
        self.assertEqual(res.activity, self.act_piling)
        self.assertEqual(res.confidence, 0.98)
        self.assertFalse(res.needs_review)

    def test_linking_empty_project_activities_returns_unmatched_review(self):
        from projects.linking import link_progress_to_activity

        empty_proj = Project.objects.create(
            name='Empty Schedule',
            code='EMP-S',
            start_date=self.today,
            end_date=self.today + timedelta(days=10),
        )
        res = link_progress_to_activity(empty_proj, raw_text='Excavation done')
        self.assertIsNone(res.activity)
        self.assertEqual(res.method, DailyProgressLog.MatchMethod.UNMATCHED)
        self.assertTrue(res.needs_review)

    def test_linking_empty_query_returns_unmatched_review(self):
        from projects.linking import link_progress_to_activity

        res = link_progress_to_activity(self.project, activity_ref='   ', raw_text='')
        self.assertIsNone(res.activity)
        self.assertEqual(res.method, DailyProgressLog.MatchMethod.UNMATCHED)
        self.assertTrue(res.needs_review)

    def test_linking_close_tie_between_two_activities_flags_review(self):
        from projects.linking import link_progress_to_activity

        tie_proj = Project.objects.create(
            name='Tie Project',
            code='TIE-1',
            start_date=self.today,
            end_date=self.today + timedelta(days=10),
        )
        ScheduleActivity.objects.create(
            project=tie_proj,
            activity_id='TIE-1',
            name='North Tower Concrete Slab',
            planned_start=self.today,
            planned_end=self.today + timedelta(days=5),
        )
        ScheduleActivity.objects.create(
            project=tie_proj,
            activity_id='TIE-2',
            name='South Tower Concrete Slab',
            planned_start=self.today,
            planned_end=self.today + timedelta(days=5),
        )
        res = link_progress_to_activity(tie_proj, raw_text='Tower Concrete Slab curing')
        self.assertTrue(res.needs_review)

    def test_submit_progress_rejects_zero_quantity_and_increment(self):
        self.client.force_login(self.sup)
        resp = self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': self.project.pk,
                'activity': self.act_piling.pk,
                'report_date': self.today.isoformat(),
                'quantity_completed': '0',
                'progress_increment': '0',
                'work_description': 'Prepared equipment only',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'positive quantity completed')

    def test_submit_progress_persists_activity_match_and_history_manual(self):
        self.client.force_login(self.sup)
        resp = self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': self.project.pk,
                'activity': self.act_piling.pk,
                'report_date': self.today.isoformat(),
                'quantity_completed': '15',
                'unit': 'piles',
                'work_description': 'Completed 15 bore piles on pier 2',
            },
        )
        self.assertRedirects(resp, reverse('dashboard:supervisor_dashboard'))
        log = DailyProgressLog.objects.filter(
            project=self.project, work_description='Completed 15 bore piles on pier 2'
        ).latest('id')
        match = ActivityMatch.objects.get(progress_log=log)
        self.assertEqual(match.suggested_activity, self.act_piling)
        self.assertTrue(match.is_selected)
        self.assertTrue(
            ActivityHistory.objects.filter(
                project=self.project,
                entity_type='DailyProgressLog',
                entity_id=log.pk,
                action=ActivityHistory.Action.SUBMIT,
            ).exists()
        )

    def test_submit_progress_persists_ranked_candidates_and_history_auto(self):
        self.client.force_login(self.sup)
        self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': self.project.pk,
                'activity': '',
                'report_date': self.today.isoformat(),
                'quantity_completed': '5',
                'work_description': 'Piling and bore pour work progress',
            },
        )
        log = DailyProgressLog.objects.filter(
            project=self.project, work_description='Piling and bore pour work progress'
        ).latest('id')
        self.assertGreaterEqual(ActivityMatch.objects.filter(progress_log=log).count(), 1)
        self.assertIsNotNone(log.suggested_activity)

    def test_progress_link_review_updates_activity_match_creates_review_and_history(self):
        log = DailyProgressLog.objects.create(
            project=self.project,
            activity=self.act_girder,
            suggested_activity=self.act_girder,
            submitted_by=self.sup,
            report_date=self.today,
            quantity_completed=Decimal('10.00'),
            work_description='Ambiguous span work',
            match_method=DailyProgressLog.MatchMethod.TEXT_UNCERTAIN,
            match_confidence=0.45,
            needs_review=True,
            status=DailyProgressLog.Status.SUBMITTED,
        )
        ActivityMatch.objects.create(
            progress_log=log,
            suggested_activity=self.act_girder,
            confidence_score=Decimal('0.4500'),
            match_method=DailyProgressLog.MatchMethod.TEXT_UNCERTAIN,
            rank=1,
            is_selected=False,
        )
        self.client.force_login(self.pm)
        self.client.post(
            reverse('projects:progress_link_review', kwargs={'pk': self.project.pk, 'log_pk': log.pk}),
            {'activity': self.act_piling.pk, 'remarks': 'Reassigned to piling team'},
        )
        log.refresh_from_db()
        self.assertEqual(log.activity, self.act_piling)
        self.assertFalse(log.needs_review)
        self.assertFalse(ActivityMatch.objects.get(progress_log=log, suggested_activity=self.act_girder).is_selected)
        self.assertTrue(ActivityMatch.objects.get(progress_log=log, suggested_activity=self.act_piling).is_selected)
        self.assertEqual(ProgressReview.objects.filter(progress_log=log).count(), 1)
        self.assertTrue(
            ActivityHistory.objects.filter(
                project=self.project,
                entity_id=log.pk,
                action=ActivityHistory.Action.REVIEW,
            ).exists()
        )

    def test_progress_approve_and_reject_create_progress_review_and_history(self):
        log = DailyProgressLog.objects.create(
            project=self.project,
            activity=self.act_piling,
            submitted_by=self.sup,
            report_date=self.today,
            quantity_completed=Decimal('20.00'),
            work_description='Verified concrete pour',
            needs_review=False,
            status=DailyProgressLog.Status.SUBMITTED,
        )
        self.client.force_login(self.pm)
        self.client.post(
            reverse('projects:progress_log_status', kwargs={'pk': self.project.pk, 'log_pk': log.pk}),
            {'decision': DailyProgressLog.Status.APPROVED, 'remarks': 'Site log verified'},
        )
        log.refresh_from_db()
        self.assertEqual(log.status, DailyProgressLog.Status.APPROVED)
        self.assertEqual(log.reviewer_remarks, 'Site log verified')
        self.assertTrue(ProgressReview.objects.filter(progress_log=log, new_status=DailyProgressLog.Status.APPROVED).exists())
        self.assertTrue(
            ActivityHistory.objects.filter(
                project=self.project, entity_id=log.pk, action=ActivityHistory.Action.APPROVE
            ).exists()
        )

        # Now reject another log
        log2 = DailyProgressLog.objects.create(
            project=self.project,
            activity=self.act_piling,
            submitted_by=self.sup,
            report_date=self.today,
            quantity_completed=Decimal('5.00'),
            work_description='Duplicate entry',
            needs_review=False,
            status=DailyProgressLog.Status.SUBMITTED,
        )
        self.client.post(
            reverse('projects:progress_log_status', kwargs={'pk': self.project.pk, 'log_pk': log2.pk}),
            {'decision': DailyProgressLog.Status.REJECTED, 'remarks': 'Duplicate submission'},
        )
        self.assertTrue(ProgressReview.objects.filter(progress_log=log2, new_status=DailyProgressLog.Status.REJECTED).exists())
        self.assertTrue(
            ActivityHistory.objects.filter(
                project=self.project, entity_id=log2.pk, action=ActivityHistory.Action.REJECT
            ).exists()
        )

    def test_progress_cannot_approve_unlinked_or_uncertain_log(self):
        uncertain = DailyProgressLog.objects.create(
            project=self.project,
            activity=None,
            submitted_by=self.sup,
            report_date=self.today,
            quantity_completed=Decimal('10.00'),
            work_description='Unlinked log',
            needs_review=True,
            status=DailyProgressLog.Status.SUBMITTED,
        )
        self.client.force_login(self.pm)
        self.client.post(
            reverse('projects:progress_log_status', kwargs={'pk': self.project.pk, 'log_pk': uncertain.pk}),
            {'decision': DailyProgressLog.Status.APPROVED},
        )
        uncertain.refresh_from_db()
        self.assertEqual(uncertain.status, DailyProgressLog.Status.SUBMITTED)

        # Rejecting an unlinked/uncertain false entry directly works and clears needs_review
        self.client.post(
            reverse('projects:progress_log_status', kwargs={'pk': self.project.pk, 'log_pk': uncertain.pk}),
            {'decision': DailyProgressLog.Status.REJECTED, 'remarks': 'Invalid mobilization claim'},
        )
        uncertain.refresh_from_db()
        self.assertEqual(uncertain.status, DailyProgressLog.Status.REJECTED)
        self.assertFalse(uncertain.needs_review)
        self.assertEqual(uncertain.reviewer_remarks, 'Invalid mobilization claim')

    def test_analytics_csv_export_contains_summary_and_logs_notification(self):
        self.client.force_login(self.pm)
        resp = self.client.get(reverse('projects:analytics_export_csv'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'text/csv')
        body = resp.content.decode('utf-8')
        self.assertIn('InfraTrack Progress Analytics Report', body)
        self.assertIn('MVD-A001', body)
        self.assertTrue(
            ActivityNotification.objects.filter(category=ActivityNotification.Category.REPORT).exists()
        )


class DocumentsMediaProtectionAndNotificationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.password = 'DocMedia!2026'
        cls.admin = User.objects.create_user(
            username='dm_admin',
            email='dm_admin@infratrack.local',
            password=cls.password,
            role=User.Role.ADMIN,
        )
        cls.pm = User.objects.create_user(
            username='dm_pm',
            email='dm_pm@infratrack.local',
            password=cls.password,
            role=User.Role.PROJECT_MANAGER,
        )
        cls.sup = User.objects.create_user(
            username='dm_sup',
            email='dm_sup@infratrack.local',
            password=cls.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        cls.outsider = User.objects.create_user(
            username='dm_outsider',
            email='dm_outsider@infratrack.local',
            password=cls.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        cls.proj_a = Project.objects.create(
            name='Allowed Canal',
            code='CAN-A',
            start_date=cls.today,
            end_date=cls.today + timedelta(days=30),
            manager=cls.pm,
            created_by=cls.pm,
        )
        cls.proj_a.supervisors.add(cls.sup)
        cls.proj_b = Project.objects.create(
            name='Foreign Canal',
            code='CAN-B',
            start_date=cls.today,
            end_date=cls.today + timedelta(days=30),
            manager=cls.admin,
            created_by=cls.admin,
        )
        cls.act_b = ScheduleActivity.objects.create(
            project=cls.proj_b,
            activity_id='CANB-1',
            name='Foreign Act',
            planned_start=cls.today,
            planned_end=cls.today + timedelta(days=10),
        )
        cls.log_b = DailyProgressLog.objects.create(
            project=cls.proj_b,
            activity=cls.act_b,
            report_date=cls.today,
            quantity_completed=Decimal('10.00'),
        )

    def test_document_upload_rejects_cross_project_activity_or_progress_log(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                self.client.force_login(self.admin)
                resp = self.client.post(
                    reverse('projects:upload_documents'),
                    {
                        'project': self.proj_a.pk,
                        'activity': self.act_b.pk,
                        'progress_log': self.log_b.pk,
                        'title': 'Mismatched Doc',
                        'document_type': ProjectDocument.DocumentType.SITE_REPORT,
                        'file': SimpleUploadedFile('site.pdf', b'%PDF-1.4', content_type='application/pdf'),
                    },
                )
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, 'does not belong to the chosen project')

    def test_document_upload_defaults_title_to_filename_and_logs_history(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                self.client.force_login(self.sup)
                resp = self.client.post(
                    reverse('projects:upload_documents'),
                    {
                        'project': self.proj_a.pk,
                        'title': '',
                        'document_type': ProjectDocument.DocumentType.SITE_REPORT,
                        'file': SimpleUploadedFile('daily_check.txt', b'notes', content_type='text/plain'),
                    },
                )
                self.assertRedirects(resp, reverse('projects:upload_documents'))
                doc = ProjectDocument.objects.get(project=self.proj_a, title='daily_check.txt')
                self.assertTrue(
                    ActivityHistory.objects.filter(
                        project=self.proj_a,
                        entity_type='ProjectDocument',
                        entity_id=doc.pk,
                        action=ActivityHistory.Action.UPLOAD,
                    ).exists()
                )

    def test_document_delete_permissions_for_uploader_pm_and_other_supervisor(self):
        other_sup = User.objects.create_user(
            username='dm_sup2',
            email='dm_sup2@infratrack.local',
            password=self.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        self.proj_a.supervisors.add(other_sup)
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                doc = ProjectDocument.objects.create(
                    project=self.proj_a,
                    uploaded_by=self.sup,
                    title='Sup Uploaded',
                    file=SimpleUploadedFile('rep.txt', b'abc', content_type='text/plain'),
                )
                self.client.force_login(other_sup)
                self.client.post(reverse('projects:document_delete', kwargs={'doc_pk': doc.pk}))
                self.assertTrue(ProjectDocument.objects.filter(pk=doc.pk).exists())

                self.client.force_login(self.pm)
                self.client.post(reverse('projects:document_delete', kwargs={'doc_pk': doc.pk}))
                self.assertFalse(ProjectDocument.objects.filter(pk=doc.pk).exists())

    def test_document_download_returns_404_when_file_missing_on_disk(self):
        doc = ProjectDocument.objects.create(
            project=self.proj_a,
            uploaded_by=self.sup,
            title='Missing Disk File',
            file='projects/documents/nonexistent_missing_file.pdf',
        )
        self.client.force_login(self.sup)
        resp = self.client.get(reverse('projects:document_download', kwargs={'doc_pk': doc.pk}))
        self.assertEqual(resp.status_code, 404)

    def test_protected_media_blocks_anonymous_and_unauthorized_users(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media, DEBUG=True):
                doc = ProjectDocument.objects.create(
                    project=self.proj_a,
                    uploaded_by=self.sup,
                    title='Protected Media Doc',
                    file=SimpleUploadedFile('secret_spec.txt', b'top-secret', content_type='text/plain'),
                )
                media_url = f'/media/{doc.file.name}'

                # Anonymous user is redirected to login
                anon_resp = self.client.get(media_url)
                self.assertEqual(anon_resp.status_code, 302)
                self.assertIn(reverse('accounts:login'), anon_resp['Location'])

                # Outsider not on proj_a gets 404
                self.client.force_login(self.outsider)
                self.assertEqual(self.client.get(media_url).status_code, 404)

    def test_protected_media_allows_authorized_project_member(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media, DEBUG=True):
                doc = ProjectDocument.objects.create(
                    project=self.proj_a,
                    uploaded_by=self.sup,
                    title='Authorized Media Doc',
                    file=SimpleUploadedFile('allowed_spec.txt', b'allowed-bytes', content_type='text/plain'),
                )
                self.client.force_login(self.sup)
                resp = self.client.get(f'/media/{doc.file.name}')
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(b''.join(resp.streaming_content), b'allowed-bytes')

    def test_unread_notification_badge_respects_read_receipt_across_secondary_views(self):
        notif = ActivityNotification.objects.create(
            project=self.proj_a,
            category=ActivityNotification.Category.PROJECT,
            title='Shared Badge Test',
        )
        NotificationReadReceipt.objects.create(notification=notif, user=self.pm)
        self.client.force_login(self.pm)
        for url in (
            reverse('projects:project_list'),
            reverse('projects:submit_progress'),
            reverse('projects:upload_documents'),
            reverse('accounts:settings'),
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.context['unread_notification_count'], 0)

    def test_mark_single_notification_read_for_other_project_returns_404(self):
        foreign_notif = ActivityNotification.objects.create(
            project=self.proj_b,
            category=ActivityNotification.Category.PROJECT,
            title='Foreign Project Event',
        )
        self.client.force_login(self.sup)
        resp = self.client.post(
            reverse('projects:mark_notification_read', kwargs={'notif_pk': foreign_notif.pk})
        )
        self.assertEqual(resp.status_code, 404)

    def test_notifications_view_surfaces_activity_history_entries(self):
        ActivityHistory.objects.create(
            user=self.pm,
            project=self.proj_a,
            entity_type='Project',
            entity_id=self.proj_a.pk,
            action=ActivityHistory.Action.CREATE,
            summary='Audit trail visible in notifications page',
        )
        self.client.force_login(self.sup)
        resp = self.client.get(reverse('projects:notifications'))
        self.assertContains(resp, 'Audit trail visible in notifications page')

    def test_notifications_view_pagination_twelve_per_page(self):
        for idx in range(14):
            ActivityNotification.objects.create(
                project=self.proj_a,
                recipient=self.pm,
                category=ActivityNotification.Category.PROJECT,
                title=f'Paged Notif {idx:02d}',
            )
        self.client.force_login(self.pm)
        p1 = self.client.get(reverse('projects:notifications'))
        p2 = self.client.get(reverse('projects:notifications'), {'page': '2'})
        self.assertEqual(len(p1.context['notification_rows']), 12)
        self.assertGreaterEqual(len(p2.context['notification_rows']), 2)


class ValidationAndIdempotencyRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.password = 'RegFix!2026'
        cls.pm = User.objects.create_user(
            username='reg_pm',
            email='reg_pm@infratrack.local',
            password=cls.password,
            role=User.Role.PROJECT_MANAGER,
        )
        cls.sup = User.objects.create_user(
            username='reg_sup',
            email='reg_sup@infratrack.local',
            password=cls.password,
            role=User.Role.SITE_SUPERVISOR,
        )
        cls.project = Project.objects.create(
            name='Validation Bridge',
            code='VAL-1',
            status=Project.Status.ACTIVE,
            start_date=cls.today - timedelta(days=5),
            end_date=cls.today + timedelta(days=30),
            manager=cls.pm,
            created_by=cls.pm,
        )
        cls.project.supervisors.add(cls.sup)
        cls.act = ScheduleActivity.objects.create(
            project=cls.project,
            activity_id='VAL-A1',
            name='Foundation Excavation',
            planned_start=cls.today - timedelta(days=2),
            planned_end=cls.today + timedelta(days=10),
            planned_quantity=Decimal('200.00'),
            unit='m3',
            weight=Decimal('100.00'),
            assigned_supervisor=cls.sup,
        )

    def test_empty_zero_byte_file_upload_rejected(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                self.client.force_login(self.sup)
                empty_file = SimpleUploadedFile('empty.pdf', b'', content_type='application/pdf')
                resp = self.client.post(
                    reverse('projects:upload_documents'),
                    {
                        'project': self.project.pk,
                        'title': 'Zero Byte Doc',
                        'document_type': ProjectDocument.DocumentType.SITE_REPORT,
                        'file': empty_file,
                    },
                )
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, 'empty')
                self.assertFalse(ProjectDocument.objects.filter(title='Zero Byte Doc').exists())

                # Also verify 0-byte supporting file on submit_progress is rejected
                prog_empty = self.client.post(
                    reverse('projects:submit_progress'),
                    {
                        'project': self.project.pk,
                        'activity': self.act.pk,
                        'report_date': self.today.isoformat(),
                        'quantity_completed': '10',
                        'work_description': 'With zero byte attachment',
                        'supporting_files': [SimpleUploadedFile('zero.txt', b'', content_type='text/plain')],
                    },
                )
                self.assertEqual(prog_empty.status_code, 200)
                self.assertContains(prog_empty, 'cannot be empty')

    def test_negative_quantity_with_positive_increment_rejected(self):
        self.client.force_login(self.sup)
        resp = self.client.post(
            reverse('projects:submit_progress'),
            {
                'project': self.project.pk,
                'activity': self.act.pk,
                'report_date': self.today.isoformat(),
                'quantity_completed': '-10',
                'progress_increment': '25',
                'work_description': 'Negative quantity attempt',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'cannot be negative')
        self.assertEqual(DailyProgressLog.objects.filter(project=self.project).count(), 0)

    def test_duplicate_approval_does_not_create_duplicate_review_or_double_count(self):
        log = DailyProgressLog.objects.create(
            project=self.project,
            activity=self.act,
            submitted_by=self.sup,
            report_date=self.today,
            quantity_completed=Decimal('40.00'),
            unit='m3',
            work_description='Excavated 40 m3 footing trench',
            needs_review=False,
            status=DailyProgressLog.Status.SUBMITTED,
        )
        self.client.force_login(self.pm)
        status_url = reverse(
            'projects:progress_log_status',
            kwargs={'pk': self.project.pk, 'log_pk': log.pk},
        )
        self.client.post(status_url, {'decision': DailyProgressLog.Status.APPROVED, 'remarks': 'Approved once'})
        self.client.post(status_url, {'decision': DailyProgressLog.Status.APPROVED, 'remarks': 'Duplicate replay'})

        self.assertEqual(ProgressReview.objects.filter(progress_log=log).count(), 1)
        self.assertEqual(
            ActivityHistory.objects.filter(
                entity_type='DailyProgressLog',
                entity_id=log.pk,
                action=ActivityHistory.Action.APPROVE,
            ).count(),
            1,
        )
        self.assertAlmostEqual(self.act.actual_percent_in_range(), 20.0)

    def test_supervisor_dashboard_filters_by_project_status_and_dates(self):
        self.client.force_login(self.sup)
        resp = self.client.get(
            reverse('dashboard:supervisor_dashboard'),
            {
                'project': str(self.project.pk),
                'activity_status': 'Delayed',
                'date_from': (self.today - timedelta(days=5)).isoformat(),
                'date_to': (self.today + timedelta(days=15)).isoformat(),
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context['assigned_activities']), 1)
        self.assertEqual(resp.context['assigned_activities'][0]['activity'].pk, self.act.pk)


class CityWaterPipelineEndToEndTests(TestCase):
    """Complete Part 2 end-to-end workflow test using isolated test database accounts."""

    def test_city_water_pipeline_complete_workflow(self):
        from datetime import date

        password = 'E2EWorkflow!2026'

        # Step 1: Admin logs in and creates/verifies the test users
        admin_test = User.objects.create_user(
            username='admin_test',
            email='admin_test@infratrack.local',
            password=password,
            first_name='Admin',
            last_name='Tester',
            role=User.Role.ADMIN,
            is_staff=True,
        )
        self.client.force_login(admin_test)
        self.assertEqual(self.client.get(reverse('dashboard:main_dashboard')).status_code, 200)

        for uname, uemail, fname, role, emp_id in [
            ('manager_test', 'manager_test@infratrack.local', 'Meera Manager', User.Role.PROJECT_MANAGER, 'EMP-M1'),
            ('supervisor_test', 'supervisor_test@infratrack.local', 'Surya Supervisor', User.Role.SITE_SUPERVISOR, 'EMP-S1'),
            ('supervisor_other_test', 'supervisor_other_test@infratrack.local', 'Other Supervisor', User.Role.SITE_SUPERVISOR, 'EMP-S2'),
        ]:
            resp = self.client.post(
                reverse('accounts:user_create'),
                {
                    'full_name': fname,
                    'username': uname,
                    'email': uemail,
                    'role': role,
                    'employee_id': emp_id,
                    'organization': 'Municipal Works',
                    'designation': 'Engineer',
                    'is_active': 'on',
                    'password1': password,
                    'password2': password,
                },
            )
            self.assertRedirects(resp, reverse('accounts:user_management'))

        manager_test = User.objects.get(username='manager_test')
        supervisor_test = User.objects.get(username='supervisor_test')
        supervisor_other_test = User.objects.get(username='supervisor_other_test')
        self.assertEqual(manager_test.profile.employee_id, 'EMP-M1')
        self.assertTrue(supervisor_test.is_active)

        # Step 2: Project Manager creates City Water Pipeline Project, assigns supervisor_test, and creates 3 activities
        self.client.force_login(manager_test)
        create_proj_resp = self.client.post(
            reverse('projects:project_create'),
            {
                'code': 'CWP-2026',
                'name': 'City Water Pipeline Project',
                'client_organization': 'Municipal Corporation',
                'location': 'Zone 4 Trunk Line',
                'status': Project.Status.ACTIVE,
                'start_date': '2026-12-01',
                'end_date': '2026-12-31',
                'budget': '5000000.00',
                'manager': manager_test.pk,
                'supervisors': [supervisor_test.pk],
                'description': '300mm DI trunk water distribution pipeline.',
            },
        )
        project = Project.objects.get(code='CWP-2026')
        self.assertRedirects(create_proj_resp, reverse('projects:project_detail', kwargs={'pk': project.pk}))
        self.assertEqual(project.client_organization, 'Municipal Corporation')
        self.assertTrue(
            ProjectAssignment.objects.filter(
                project=project,
                user=supervisor_test,
                role_on_project=ProjectAssignment.ProjectRole.SUPERVISOR,
                is_active=True,
            ).exists()
        )

        activities_spec = [
            ('CWP-A01', 'Excavation', 'Trench excavation for water main', '2026-12-01', '2026-12-10', '500', 'm', '25'),
            ('CWP-A02', 'Pipe Laying', '300mm DI pipe laying and jointing', '2026-12-05', '2026-12-22', '1000', 'm', '50'),
            ('CWP-A03', 'Backfilling', 'Sand bedding and trench backfilling', '2026-12-18', '2026-12-31', '500', 'm', '25'),
        ]
        for aid, aname, desc, pstart, pend, pqty, unit, wt in activities_spec:
            act_resp = self.client.post(
                reverse('projects:activity_create', kwargs={'pk': project.pk}),
                {
                    'activity_id': aid,
                    'name': aname,
                    'description': desc,
                    'planned_start': pstart,
                    'planned_end': pend,
                    'planned_quantity': pqty,
                    'unit': unit,
                    'weight': wt,
                    'assigned_supervisor': supervisor_test.pk,
                },
            )
            self.assertRedirects(act_resp, reverse('projects:project_detail', kwargs={'pk': project.pk}))

        act_excavation = ScheduleActivity.objects.get(activity_id='CWP-A01')
        act_pipe = ScheduleActivity.objects.get(activity_id='CWP-A02')
        act_backfill = ScheduleActivity.objects.get(activity_id='CWP-A03')
        self.assertEqual(project.activities.count(), 3)

        # Step 3: Site Supervisor checks dashboard (including filtered Assigned Activities), submits daily progress report + evidence
        self.client.force_login(supervisor_test)
        sup_dash = self.client.get(reverse('dashboard:supervisor_dashboard'), {'project': str(project.pk)})
        self.assertContains(sup_dash, 'City Water Pipeline Project')
        self.assertContains(sup_dash, 'Excavation')
        self.assertContains(sup_dash, 'Pipe Laying')
        self.assertContains(sup_dash, 'Backfilling')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                evidence_file = SimpleUploadedFile(
                    'chainage_2_400_photo.jpg',
                    b'\xff\xd8\xff\xe0fake-jpeg-data',
                    content_type='image/jpeg',
                )
                sub_resp = self.client.post(
                    reverse('projects:submit_progress'),
                    {
                        'project': project.pk,
                        'activity': '',
                        'report_date': '2026-12-08',
                        'quantity_completed': '120',
                        'unit': 'm',
                        'work_description': 'Completed 120m of 300mm DI pipe laying near chainage 2+400.',
                        'delay_remarks': 'Minor dewatering ongoing.',
                        'supporting_files': [evidence_file],
                    },
                )
                self.assertRedirects(sub_resp, reverse('dashboard:supervisor_dashboard'))

                log = DailyProgressLog.objects.get(
                    project=project,
                    work_description__icontains='chainage 2+400',
                )
                self.assertEqual(log.status, DailyProgressLog.Status.SUBMITTED)
                self.assertEqual(log.documents.count(), 1)
                evidence_doc = log.documents.first()
                # Pending report MUST NOT inflate actual progress yet
                self.assertEqual(act_pipe.actual_percent_in_range(), 0.0)

                # Step 4: Project Manager reviews progress, confirms Pipe Laying link (if queued), and approves with remarks
                self.client.force_login(manager_test)
                detail_prog = self.client.get(
                    reverse('projects:project_detail', kwargs={'pk': project.pk}) + '?tab=progress'
                )
                self.assertContains(detail_prog, '120.00')
                self.assertContains(detail_prog, 'chainage_2_400_photo.jpg')

                if log.needs_review or log.activity_id != act_pipe.pk:
                    self.client.post(
                        reverse(
                            'projects:progress_link_review',
                            kwargs={'pk': project.pk, 'log_pk': log.pk},
                        ),
                        {'activity': act_pipe.pk, 'remarks': 'Confirmed Pipe Laying task'},
                    )
                    log.refresh_from_db()

                self.client.post(
                    reverse(
                        'projects:progress_log_status',
                        kwargs={'pk': project.pk, 'log_pk': log.pk},
                    ),
                    {
                        'decision': DailyProgressLog.Status.APPROVED,
                        'remarks': 'Chainage 2+400 pipe alignment verified via site photo.',
                    },
                )

                # Step 5: Verify Database & Analytics
                log.refresh_from_db()
                self.assertEqual(log.status, DailyProgressLog.Status.APPROVED)
                self.assertEqual(log.activity, act_pipe)
                self.assertEqual(log.reviewer_remarks, 'Chainage 2+400 pipe alignment verified via site photo.')
                # 120m / 1000m = 12.0%
                self.assertAlmostEqual(act_pipe.actual_percent_in_range(), 12.0)
                self.assertEqual(act_excavation.actual_percent_in_range(), 0.0)
                self.assertEqual(act_backfill.actual_percent_in_range(), 0.0)
                self.assertTrue(
                    ActivityHistory.objects.filter(
                        project=project,
                        entity_id=log.pk,
                        action=ActivityHistory.Action.APPROVE,
                    ).exists()
                )
                analytics_resp = self.client.get(
                    reverse('projects:analytics'),
                    {'project': str(project.pk)},
                )
                self.assertEqual(analytics_resp.status_code, 200)
                # Weighted actual across 25% Exc (0) + 50% Pipe (12%) + 25% Backfill (0) = 6.0%
                self.assertEqual(analytics_resp.context['overall_actual_progress'], 6.0)
                csv_resp = self.client.get(
                    reverse('projects:analytics_export_csv'),
                    {'project': str(project.pk)},
                )
                self.assertIn('CWP-A02', csv_resp.content.decode('utf-8'))

                # Step 6: Site Supervisor verifies approved status, remarks, notification, and updated progress
                self.client.force_login(supervisor_test)
                hist_resp = self.client.get(reverse('projects:submission_history'))
                self.assertContains(hist_resp, 'Approved')
                self.assertContains(hist_resp, 'Chainage 2+400 pipe alignment verified via site photo.')
                notif_resp = self.client.get(reverse('projects:notifications'))
                self.assertContains(notif_resp, 'Progress approved')
                sup_dash_after = self.client.get(
                    reverse('dashboard:supervisor_dashboard'), {'project': str(project.pk)}
                )
                self.assertContains(sup_dash_after, '1000.00 / 120.0 m (12.0%)')

                # Step 7: Rejection Scenario
                self.client.post(
                    reverse('projects:submit_progress'),
                    {
                        'project': project.pk,
                        'activity': act_pipe.pk,
                        'report_date': '2026-12-08',
                        'quantity_completed': '80',
                        'unit': 'm',
                        'work_description': 'Completed 80m pressure testing section.',
                    },
                )
                rej_log = DailyProgressLog.objects.get(
                    project=project,
                    work_description='Completed 80m pressure testing section.',
                )
                self.client.force_login(manager_test)
                self.client.post(
                    reverse(
                        'projects:progress_log_status',
                        kwargs={'pk': project.pk, 'log_pk': rej_log.pk},
                    ),
                    {
                        'decision': DailyProgressLog.Status.REJECTED,
                        'remarks': 'Pressure gauge calibration sheet not attached.',
                    },
                )
                rej_log.refresh_from_db()
                self.assertEqual(rej_log.status, DailyProgressLog.Status.REJECTED)
                self.assertAlmostEqual(act_pipe.actual_percent_in_range(), 12.0)

                self.client.force_login(supervisor_test)
                hist_rej = self.client.get(reverse('projects:submission_history'))
                self.assertContains(hist_rej, 'Rejected')
                self.assertContains(hist_rej, 'Pressure gauge calibration sheet not attached.')

                # Step 8: Unauthorized Access checks using supervisor_other_test
                self.client.force_login(supervisor_other_test)
                self.assertEqual(
                    self.client.get(reverse('projects:project_detail', kwargs={'pk': project.pk})).status_code,
                    404,
                )
                self.assertEqual(
                    self.client.get(reverse('projects:document_download', kwargs={'doc_pk': evidence_doc.pk})).status_code,
                    404,
                )
                self.assertEqual(
                    self.client.get(f'/media/{evidence_doc.file.name}').status_code,
                    404,
                )
                self.assertRedirects(
                    self.client.get(
                        reverse(
                            'projects:activity_edit',
                            kwargs={'pk': project.pk, 'act_pk': act_pipe.pk},
                        )
                    ),
                    reverse('dashboard:supervisor_dashboard'),
                )
                self.assertRedirects(
                    self.client.post(
                        reverse(
                            'projects:progress_log_status',
                            kwargs={'pk': project.pk, 'log_pk': rej_log.pk},
                        ),
                        {'decision': DailyProgressLog.Status.APPROVED},
                    ),
                    reverse('dashboard:supervisor_dashboard'),
                )
                unauth_prog = self.client.post(
                    reverse('projects:submit_progress'),
                    {
                        'project': project.pk,
                        'activity': act_pipe.pk,
                        'report_date': '2026-12-08',
                        'quantity_completed': '50',
                        'work_description': 'Unauthorized submission attempt',
                    },
                )
                self.assertEqual(unauth_prog.status_code, 200)
                self.assertFalse(
                    DailyProgressLog.objects.filter(
                        project=project,
                        work_description='Unauthorized submission attempt',
                    ).exists()
                )


class PersistentMediaAndDeploymentTests(TestCase):
    """Tests for S3-compatible media helpers, media sync command, and production routing."""

    def test_favicon_redirects_to_static_svg(self):
        response = self.client.get('/favicon.ico')
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response['Location'].endswith('/static/img/favicon.svg'))

    def test_open_protected_media_file_maps_s3_not_found_to_404(self):
        class FakeMissingField:
            def __bool__(self):
                return True

            def open(self, mode='rb'):
                raise ClientError(
                    {'Error': {'Code': 'NoSuchKey', 'Message': 'Not found'}},
                    'GetObject',
                )

        with self.assertRaises(Http404):
            open_protected_media_file(FakeMissingField(), missing_message='Missing object')

    def test_sync_media_to_storage_requires_remote_or_allow_local_and_syncs_files(self):
        with tempfile.TemporaryDirectory() as src_dir, tempfile.TemporaryDirectory() as dst_dir:
            cover_path = Path(src_dir) / 'projects' / 'covers' / 'site.jpg'
            doc_path = Path(src_dir) / 'projects' / 'documents' / 'note.txt'
            cover_path.parent.mkdir(parents=True, exist_ok=True)
            doc_path.parent.mkdir(parents=True, exist_ok=True)
            cover_path.write_bytes(b'fake-jpg-bytes')
            doc_path.write_text('hello-doc', encoding='utf-8')

            with override_settings(MEDIA_ROOT=dst_dir):
                with self.assertRaises(CommandError):
                    call_command('sync_media_to_storage', source=src_dir)

                dry_out = io.StringIO()
                call_command(
                    'sync_media_to_storage',
                    source=src_dir,
                    dry_run=True,
                    allow_local=True,
                    stdout=dry_out,
                )
                self.assertIn('DRY-RUN UPLOAD: projects/covers/site.jpg', dry_out.getvalue())
                self.assertFalse((Path(dst_dir) / 'projects' / 'covers' / 'site.jpg').exists())

                out = io.StringIO()
                call_command(
                    'sync_media_to_storage',
                    source=src_dir,
                    allow_local=True,
                    stdout=out,
                )
                self.assertIn('2 uploaded, 0 skipped', out.getvalue())
                self.assertEqual(
                    (Path(dst_dir) / 'projects' / 'documents' / 'note.txt').read_text(encoding='utf-8'),
                    'hello-doc',
                )

                skip_out = io.StringIO()
                call_command(
                    'sync_media_to_storage',
                    source=src_dir,
                    allow_local=True,
                    stdout=skip_out,
                )
                self.assertIn('0 uploaded, 2 skipped', skip_out.getvalue())












