from django.conf import settings
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse
from django.utils.http import urlencode


class LoginRequiredMiddleware:
    """Protect all internal pages from unauthenticated access."""

    PUBLIC_URL_NAMES = {
        'accounts:root',
        'accounts:login',
        'accounts:register',
        'accounts:password_reset',
        'accounts:password_reset_done',
        'accounts:password_reset_confirm',
        'accounts:password_reset_complete',
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            return self.get_response(request)

        path = request.path_info
        static_prefix = '/' + settings.STATIC_URL.lstrip('/')
        media_prefix = '/' + settings.MEDIA_URL.lstrip('/')
        if path.startswith(static_prefix) or path.startswith(media_prefix) or path.startswith('/admin/'):
            return self.get_response(request)

        try:
            match = resolve(path)
        except Resolver404:
            return self.get_response(request)

        if match.view_name in self.PUBLIC_URL_NAMES:
            return self.get_response(request)

        login_path = reverse(settings.LOGIN_URL)
        query = urlencode({'next': request.get_full_path()})
        return redirect(f'{login_path}?{query}')
