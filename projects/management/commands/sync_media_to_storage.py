from pathlib import Path

from django.conf import settings
from django.core.files.base import File
from django.core.files.storage import FileSystemStorage, default_storage
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    """Upload local media files into the configured Django default storage backend (e.g., S3/R2)."""

    help = 'Upload local media files to the configured persistent storage backend preserving relative keys.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--source',
            help='Local directory containing media files (defaults to pre-deploy backup if present, else MEDIA_ROOT).',
        )
        parser.add_argument(
            '--overwrite',
            action='store_true',
            help='Re-upload files even if the target object key already exists in storage.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List files that would be uploaded without modifying storage.',
        )
        parser.add_argument(
            '--allow-local',
            action='store_true',
            help='Allow running even when default_storage is local FileSystemStorage.',
        )

    def _resolve_source_dir(self, explicit_source):
        if explicit_source:
            source_dir = Path(explicit_source)
        else:
            backup_media = Path(settings.BASE_DIR) / 'backups' / 'pre_deploy_20261208_105123' / 'media'
            source_dir = backup_media if backup_media.is_dir() else Path(settings.MEDIA_ROOT)

        if not source_dir.exists() or not source_dir.is_dir():
            raise CommandError(f'Source media directory does not exist: {source_dir}')
        return source_dir.resolve()

    def handle(self, *args, **options):
        if isinstance(default_storage, FileSystemStorage) and not options['allow_local']:
            raise CommandError(
                'default_storage is local FileSystemStorage. Configure AWS_STORAGE_BUCKET_NAME '
                '(or pass --allow-local for testing) before syncing.'
            )

        source_dir = self._resolve_source_dir(options.get('source'))
        overwrite = options['overwrite']
        dry_run = options['dry_run']

        uploaded = 0
        skipped = 0

        files = sorted(path for path in source_dir.rglob('*') if path.is_file())
        for file_path in files:
            key = file_path.relative_to(source_dir).as_posix()
            exists = default_storage.exists(key)
            if exists and not overwrite:
                skipped += 1
                self.stdout.write(f'SKIP (exists): {key}')
                continue

            if dry_run:
                uploaded += 1
                action = 'OVERWRITE' if exists else 'UPLOAD'
                self.stdout.write(f'DRY-RUN {action}: {key}')
                continue

            if exists and overwrite:
                default_storage.delete(key)

            with file_path.open('rb') as handle:
                default_storage.save(key, File(handle, name=key))
            uploaded += 1
            self.stdout.write(self.style.SUCCESS(f'UPLOADED: {key}'))

        summary = f'Media sync complete from {source_dir}: {uploaded} uploaded, {skipped} skipped.'
        if dry_run:
            summary = f'[DRY-RUN] {summary}'
        self.stdout.write(self.style.SUCCESS(summary))
