from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from projects.models import (
    ActivityNotification,
    DailyProgressLog,
    Project,
    ScheduleActivity,
)

User = get_user_model()


class Command(BaseCommand):
    help = 'Seed realistic InfraTrack users, projects, schedule activities, and progress logs.'

    def handle(self, *args, **options):
        today = timezone.localdate()

        admin_user, _ = User.objects.get_or_create(
            username='admin',
            defaults={
                'email': 'admin@infratrack.local',
                'first_name': 'Harsh',
                'last_name': 'Kumar',
                'role': User.Role.ADMIN,
                'is_staff': True,
                'is_superuser': True,
            },
        )
        if not admin_user.has_usable_password():
            admin_user.set_password('AdminPass!2026')
            admin_user.save()

        pm_user, _ = User.objects.get_or_create(
            username='pm_harsh',
            defaults={
                'email': 'harsh@infratrack.local',
                'first_name': 'Harsh',
                'last_name': 'Kumar',
                'role': User.Role.PROJECT_MANAGER,
            },
        )
        if not pm_user.has_usable_password():
            pm_user.set_password('ManagerPass!2026')
            pm_user.save()

        sup_user, _ = User.objects.get_or_create(
            username='sup_riya',
            defaults={
                'email': 'riya@infratrack.local',
                'first_name': 'Riya',
                'last_name': 'Sharma',
                'role': User.Role.SITE_SUPERVISOR,
            },
        )
        if not sup_user.has_usable_password():
            sup_user.set_password('SupervisorPass!2026')
            sup_user.save()

        if Project.objects.exists():
            self.stdout.write(self.style.WARNING('Projects already exist; skipping seed.'))
            return

        p1 = Project.objects.create(
            name='Skyline Tower',
            code='INF-101',
            location='Sector 18, Gurugram',
            description='28-story commercial & residential high-rise concrete superstructure.',
            status=Project.Status.ACTIVE,
            start_date=today - timedelta(days=40),
            end_date=today + timedelta(days=60),
            budget=Decimal('45000000.00'),
            manager=pm_user,
            created_by=admin_user,
        )
        p1.supervisors.add(sup_user)

        p2 = Project.objects.create(
            name='Metro Bridge Phase II',
            code='INF-102',
            location='Yamuna Corridor',
            description='Precast segmental viaduct and pier foundation works.',
            status=Project.Status.ACTIVE,
            start_date=today - timedelta(days=55),
            end_date=today + timedelta(days=25),
            budget=Decimal('82000000.00'),
            manager=pm_user,
            created_by=admin_user,
        )
        p2.supervisors.add(sup_user)

        p3 = Project.objects.create(
            name='North Logistics Hub',
            code='INF-103',
            location='Industrial Zone B',
            description='Pre-engineered steel warehouse and internal concrete pavement.',
            status=Project.Status.COMPLETED,
            start_date=today - timedelta(days=90),
            end_date=today - timedelta(days=5),
            budget=Decimal('21000000.00'),
            manager=pm_user,
            created_by=admin_user,
        )

        # Skyline Tower activities (~85% actual vs ~60% planned -> On Track)
        a1 = ScheduleActivity.objects.create(
            project=p1,
            wbs_code='WBS-1.1',
            name='Deep Foundation & Piling',
            planned_start=today - timedelta(days=40),
            planned_end=today - timedelta(days=10),
            weight=Decimal('40.00'),
            planned_quantity=Decimal('100.00'),
            unit='piles',
        )
        a2 = ScheduleActivity.objects.create(
            project=p1,
            wbs_code='WBS-1.2',
            name='Core Wall & Column Casting',
            planned_start=today - timedelta(days=15),
            planned_end=today + timedelta(days=45),
            weight=Decimal('60.00'),
            planned_quantity=Decimal('200.00'),
            unit='m3',
        )
        DailyProgressLog.objects.create(
            project=p1,
            activity=a1,
            submitted_by=sup_user,
            report_date=today - timedelta(days=12),
            quantity_completed=Decimal('100.00'),
            workforce_count=28,
            weather_condition='Clear',
            notes='All 100 piles tested and handed over.',
            status=DailyProgressLog.Status.APPROVED,
        )
        DailyProgressLog.objects.create(
            project=p1,
            activity=a2,
            submitted_by=sup_user,
            report_date=today - timedelta(days=1),
            quantity_completed=Decimal('150.00'),
            workforce_count=42,
            weather_condition='Sunny',
            notes='Level 14 slab & column pour completed ahead of schedule.',
            status=DailyProgressLog.Status.APPROVED,
        )

        # Metro Bridge activities (~30% actual vs ~70% planned -> Delayed)
        b1 = ScheduleActivity.objects.create(
            project=p2,
            wbs_code='WBS-2.1',
            name='Pier Caps & Bearings',
            planned_start=today - timedelta(days=55),
            planned_end=today - timedelta(days=15),
            weight=Decimal('50.00'),
            planned_quantity=Decimal('20.00'),
            unit='piers',
        )
        b2 = ScheduleActivity.objects.create(
            project=p2,
            wbs_code='WBS-2.2',
            name='Segmental Girder Launching',
            planned_start=today - timedelta(days=20),
            planned_end=today + timedelta(days=25),
            weight=Decimal('50.00'),
            planned_quantity=Decimal('40.00'),
            unit='girders',
        )
        DailyProgressLog.objects.create(
            project=p2,
            activity=b1,
            submitted_by=sup_user,
            report_date=today - timedelta(days=18),
            quantity_completed=Decimal('12.00'),
            workforce_count=34,
            weather_condition='Rainy',
            notes='Excavation dewatering delayed pier cap shuttering.',
            status=DailyProgressLog.Status.APPROVED,
        )
        DailyProgressLog.objects.create(
            project=p2,
            activity=b2,
            submitted_by=sup_user,
            report_date=today - timedelta(days=2),
            quantity_completed=Decimal('4.00'),
            workforce_count=24,
            weather_condition='Windy',
            notes='Crane mobilization slowed by high wind gusts.',
            status=DailyProgressLog.Status.APPROVED,
        )

        # North Logistics Hub (Completed -> 100%)
        c1 = ScheduleActivity.objects.create(
            project=p3,
            wbs_code='WBS-3.1',
            name='Warehouse Erection & Slab',
            planned_start=today - timedelta(days=90),
            planned_end=today - timedelta(days=5),
            weight=Decimal('100.00'),
            planned_quantity=Decimal('100.00'),
            unit='%',
        )
        DailyProgressLog.objects.create(
            project=p3,
            activity=c1,
            submitted_by=sup_user,
            report_date=today - timedelta(days=6),
            quantity_completed=Decimal('100.00'),
            workforce_count=18,
            notes='Final handover inspection signed off.',
            status=DailyProgressLog.Status.APPROVED,
        )

        ActivityNotification.objects.create(
            project=p1,
            actor=sup_user,
            category=ActivityNotification.Category.PROGRESS,
            title='New progress submitted for Skyline Tower',
            message='Level 14 slab & column pour reached 150 m3 out of 200 m3.',
        )
        ActivityNotification.objects.create(
            project=p2,
            actor=pm_user,
            category=ActivityNotification.Category.ALERT,
            title="Project 'Metro Bridge Phase II' flagged delayed",
            message='Actual execution lags planned schedule due to dewatering & wind hold.',
        )
        ActivityNotification.objects.create(
            project=p3,
            actor=admin_user,
            category=ActivityNotification.Category.REPORT,
            title='Completion report generated for North Logistics Hub',
            message='Project achieved 100% completion and passed final QA.',
        )

        self.stdout.write(self.style.SUCCESS('Seeded InfraTrack projects, activities, logs, and notifications.'))
