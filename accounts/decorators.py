from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


def role_required(*allowed_roles):
    """Require authentication and one of the specified InfraTrack roles."""

    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            user = request.user
            if user.is_superuser or user.role in allowed_roles:
                return view_func(request, *args, **kwargs)

            messages.warning(
                request,
                'You do not have permission to access that workspace. Redirected to your dashboard.',
            )
            return redirect(user.get_dashboard_url_name())

        return _wrapped

    return decorator
