from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom user model supporting InfraTrack roles and email-first authentication."""

    class Role(models.TextChoices):
        ADMIN = 'admin', 'Admin'
        PROJECT_MANAGER = 'project_manager', 'Project Manager'
        SITE_SUPERVISOR = 'site_supervisor', 'Site Supervisor'

    email = models.EmailField('email address', unique=True)
    role = models.CharField(
        max_length=32,
        choices=Role.choices,
        default=Role.SITE_SUPERVISOR,
    )
    phone = models.CharField(max_length=20, blank=True)
    department = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ['username']

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        if self.is_superuser and not self.pk and self.role == self.Role.SITE_SUPERVISOR:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.get_full_name().strip() or self.username

    @property
    def is_admin_role(self):
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def is_project_manager_role(self):
        return self.role == self.Role.PROJECT_MANAGER

    @property
    def is_site_supervisor_role(self):
        return self.role == self.Role.SITE_SUPERVISOR

    def get_dashboard_url_name(self):
        """Return the landing dashboard URL name for the user's role."""
        if self.is_superuser or self.role in (self.Role.ADMIN, self.Role.PROJECT_MANAGER):
            return 'dashboard:main_dashboard'
        return 'dashboard:supervisor_dashboard'

    def __str__(self):
        return f'{self.display_name} ({self.get_role_display()})'


class UserProfile(models.Model):
    """Extended profile metadata linked one-to-one with User."""

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    employee_id = models.CharField(max_length=40, blank=True)
    organization = models.CharField(max_length=150, blank=True)
    designation = models.CharField(max_length=100, blank=True)
    bio = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user__username']

    def __str__(self):
        return f'Profile: {self.user.display_name}'
