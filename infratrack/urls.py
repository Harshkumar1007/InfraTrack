from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.urls import include, path
from django.views.static import serve

from projects.models import Project, ProjectDocument


@login_required
def protected_media_view(request, path):
    """Serve media files only to authenticated users authorized for the linked project."""
    clean_path = (path or '').lstrip('/')
    accessible = Project.objects.for_user(request.user)

    if clean_path.startswith('projects/documents/'):
        doc = ProjectDocument.objects.filter(file=clean_path, project__in=accessible).first()
        if doc is None or not doc.file:
            raise Http404('Document not found.')
        try:
            return FileResponse(doc.file.open('rb'), as_attachment=False, filename=doc.filename)
        except FileNotFoundError as exc:
            raise Http404('Document file missing.') from exc

    if clean_path.startswith('projects/covers/'):
        project = accessible.filter(cover_image=clean_path).first()
        if project is None or not project.cover_image:
            raise Http404('Image not found.')
        try:
            return FileResponse(project.cover_image.open('rb'), as_attachment=False)
        except FileNotFoundError as exc:
            raise Http404('Image file missing.') from exc

    if request.user.is_admin_role:
        from django.core.files.storage import default_storage
        if not default_storage.exists(clean_path):
            raise Http404('Media resource not found.')
        return FileResponse(default_storage.open(clean_path, 'rb'), as_attachment=False)
    raise Http404('Media resource not found.')


media_prefix = settings.MEDIA_URL.lstrip('/')

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('accounts.urls')),
    path('', include('dashboard.urls')),
    path('', include('projects.urls')),
    path(f'{media_prefix}<path:path>', protected_media_view, name='protected_media'),
]
