from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from accounts.decorators import role_required
from accounts.models import User
from projects.services import (
    build_main_dashboard_context,
    build_supervisor_dashboard_context,
)


@login_required
@role_required(User.Role.ADMIN, User.Role.PROJECT_MANAGER)
def main_dashboard_view(request):
    """Protected Main Dashboard with database-driven KPIs, charts, and activity."""
    context = build_main_dashboard_context(request.user, request.GET)
    return render(request, 'dashboard/main_dashboard.html', context)


@login_required
@role_required(
    User.Role.SITE_SUPERVISOR,
    User.Role.ADMIN,
    User.Role.PROJECT_MANAGER,
)
def supervisor_dashboard_view(request):
    """Protected Site Supervisor Dashboard scoped to assigned projects."""
    context = build_supervisor_dashboard_context(request.user, request.GET)
    return render(request, 'dashboard/supervisor_dashboard.html', context)
