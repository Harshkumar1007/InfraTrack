from django.urls import path

from . import views

app_name = 'projects'

urlpatterns = [
    path('projects/', views.project_list_view, name='project_list'),
    path('projects/create/', views.project_create_view, name='project_create'),
    path('projects/<int:pk>/', views.project_detail_view, name='project_detail'),
    path('projects/<int:pk>/edit/', views.project_edit_view, name='project_edit'),
    path('projects/<int:pk>/delete/', views.project_delete_view, name='project_delete'),
    path(
        'projects/<int:pk>/activities/create/',
        views.activity_create_view,
        name='activity_create',
    ),
    path(
        'projects/<int:pk>/activities/<int:act_pk>/edit/',
        views.activity_edit_view,
        name='activity_edit',
    ),
    path(
        'projects/<int:pk>/activities/<int:act_pk>/delete/',
        views.activity_delete_view,
        name='activity_delete',
    ),
    path(
        'projects/<int:pk>/progress/<int:log_pk>/review/',
        views.progress_link_review_view,
        name='progress_link_review',
    ),
    path(
        'projects/<int:pk>/progress/<int:log_pk>/status/',
        views.progress_log_status_view,
        name='progress_log_status',
    ),
    path('reports/', views.analytics_view, name='analytics'),
    path('reports/export/', views.analytics_export_csv_view, name='analytics_export_csv'),
    path('progress/submit/', views.submit_progress_view, name='submit_progress'),
    path('progress/history/', views.submission_history_view, name='submission_history'),
    path('documents/upload/', views.upload_documents_view, name='upload_documents'),
    path(
        'documents/<int:doc_pk>/download/',
        views.document_download_view,
        name='document_download',
    ),
    path(
        'documents/<int:doc_pk>/delete/',
        views.document_delete_view,
        name='document_delete',
    ),
    path('notifications/', views.notifications_view, name='notifications'),
    path(
        'notifications/<int:notif_pk>/read/',
        views.mark_single_notification_read_view,
        name='mark_notification_read',
    ),
    path(
        'notifications/mark-read/',
        views.mark_notifications_read_view,
        name='mark_notifications_read',
    ),
]
