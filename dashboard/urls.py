from django.urls import path

from . import views

app_name = 'dashboard'

urlpatterns = [
    path('dashboard/', views.main_dashboard_view, name='main_dashboard'),
    path(
        'supervisor/dashboard/',
        views.supervisor_dashboard_view,
        name='supervisor_dashboard',
    ),
]
