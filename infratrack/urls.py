from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.urls import include, path
from django.views.generic.base import RedirectView

from projects.models import Project, ProjectDocument
from projects.services import open_protected_media_file


@login_required
def protected_media_view(request, path):
    """Serve media files only to authenticated users authorized for the linked project."""
    clean_path = (path or '').lstrip('/')
    accessible = Project.objects.for_user(request.user)

    if clean_path.startswith('projects/documents/'):
        doc = ProjectDocument.objects.filter(file=clean_path, project__in=accessible).first()
        if doc is None or not doc.file:
            raise Http404('Document not found.')
        return FileResponse(
            open_protected_media_file(doc.file, missing_message='Document file missing.'),
            as_attachment=False,
            filename=doc.filename,
        )

    if clean_path.startswith('projects/covers/'):
        project = accessible.filter(cover_image=clean_path).first()
        if project is None or not project.cover_image:
            raise Http404('Image not found.')
        return FileResponse(
            open_protected_media_file(project.cover_image, missing_message='Image file missing.'),
            as_attachment=False,
        )

    if request.user.is_admin_role:
        return FileResponse(
            open_protected_media_file(
                storage=default_storage,
                name=clean_path,
                missing_message='Media resource not found.',
            ),
            as_attachment=False,
        )
    raise Http404('Media resource not found.')


media_prefix = settings.MEDIA_URL.lstrip('/')

urlpatterns = [
    path('favicon.ico', RedirectView.as_view(url=f'{settings.STATIC_URL}img/favicon.svg', permanent=True), name='favicon'),
    path('admin/', admin.site.urls),
    path('', include('accounts.urls')),
    path('', include('dashboard.urls')),
    path('', include('projects.urls')),
    path(f'{media_prefix}<path:path>', protected_media_view, name='protected_media'),
]
