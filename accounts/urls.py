from django.urls import path

from . import views

app_name = 'accounts'

urlpatterns = [
    path('', views.root_redirect_view, name='root'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('redirect/', views.post_login_redirect_view, name='post_login_redirect'),
    path('register/', views.register_view, name='register'),
    path(
        'forgot-password/',
        views.InfraPasswordResetView.as_view(),
        name='password_reset',
    ),
    path(
        'forgot-password/done/',
        views.InfraPasswordResetDoneView.as_view(),
        name='password_reset_done',
    ),
    path(
        'reset/<uidb64>/<token>/',
        views.InfraPasswordResetConfirmView.as_view(),
        name='password_reset_confirm',
    ),
    path(
        'reset/done/',
        views.InfraPasswordResetCompleteView.as_view(),
        name='password_reset_complete',
    ),
    path('settings/', views.settings_view, name='settings'),
    path('users/', views.user_management_view, name='user_management'),
    path('users/create/', views.user_create_view, name='user_create'),
    path('users/<int:pk>/', views.user_detail_view, name='user_detail'),
    path('users/<int:pk>/edit/', views.user_edit_view, name='user_edit'),
    path('users/<int:pk>/toggle-active/', views.user_toggle_active_view, name='user_toggle_active'),
]
