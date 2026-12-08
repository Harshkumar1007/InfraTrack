from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import User, UserProfile


@receiver(post_save, sender=User)
def ensure_user_profile(sender, instance, created, **kwargs):
    """Automatically create a UserProfile whenever a User account is created."""
    if created and not kwargs.get('raw', False):
        UserProfile.objects.get_or_create(user=instance)
