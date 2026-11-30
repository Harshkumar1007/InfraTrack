from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q

UserModel = get_user_model()


class EmailOrUsernameBackend(ModelBackend):
    """Authenticate against either email address or username (case-insensitive)."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (username or kwargs.get('email') or '').strip()
        if not identifier or password is None:
            return None

        user = (
            UserModel._default_manager.filter(
                Q(email__iexact=identifier) | Q(username__iexact=identifier)
            )
            .order_by('id')
            .first()
        )
        if user is None:
            # Mitigate timing differences when user does not exist.
            UserModel().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
