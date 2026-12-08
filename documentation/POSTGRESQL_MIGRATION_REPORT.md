# InfraTrack PostgreSQL Migration Report

**Source Database:** Local SQLite (`db.sqlite3`, preserved untouched)  
**Target Database:** PostgreSQL (`infratrack_db` with dedicated non-superuser `infratrack_user`)  
**Fixture Safety:** Implemented `raw=True` guard in `accounts/signals.py` (`ensure_user_profile`).

---

## 1. Backups Created Before Any Migration / Deployment Changes

Original `db.sqlite3` (`442368` bytes, last modified `12/8/2026 1:50:55 AM`) and `media/` were preserved completely untouched. Two complete backups exist locally (excluded from Git via `.gitignore`):

1. `backups/20261208_020658/`
   - `db.sqlite3`
   - `infratrack_sqlite_backup.json`
   - `media/` (complete recursive copy: 12 files across `projects/covers/` and `projects/documents/`)
2. `backups/pre_deploy_20261208_105123/`
   - `db.sqlite3`
   - `infratrack_backup.json` (exported with `python -X utf8 manage.py dumpdata --natural-foreign --natural-primary --exclude contenttypes --exclude auth.permission --exclude admin.logentry --exclude sessions --indent 2`)
   - `media/` (complete recursive copy: 1 cover image + 11 project documents)

---

## 2. Baseline Record Counts in SQLite (`db.sqlite3`)

Verified directly via Django ORM (`get_user_model()` = `accounts.User`):

| Model | SQLite Record Count |
|---|---:|
| `accounts.User` | 9 |
| `accounts.UserProfile` | 9 |
| `projects.Project` | 16 |
| `projects.ProjectAssignment` | 42 |
| `projects.ScheduleActivity` | 34 |
| `projects.DailyProgressLog` | 45 |
| `projects.ActivityMatch` | 41 |
| `projects.ProgressReview` | 37 |
| `projects.ProjectDocument` | 11 |
| `projects.ActivityNotification` | 35 |
| `projects.NotificationReadReceipt` | 5 |
| `projects.ActivityHistory` | 68 |

**Uploaded Files in `media/`:** 12 files (`projects/covers/1000031733.jpg` plus 11 files in `projects/documents/`).

---

## 3. Database Configuration Strategy

`infratrack/settings.py` supports three modes seamlessly without modifying existing migrations:

1. **Render Managed PostgreSQL (`DATABASE_URL`):** Parsed with `dj_database_url.parse` (`conn_max_age=60`, `conn_health_checks=True`, `connect_timeout=10`, optional `DB_SSL_REQUIRE`).
2. **Explicit PostgreSQL Variables (`DB_ENGINE=postgresql`):** Uses `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` with `django.db.backends.postgresql`.
3. **Local Fallback (`DB_ENGINE=sqlite` or unset without `DATABASE_URL`):** Uses `BASE_DIR / 'db.sqlite3'`.

---

## 4. PostgreSQL Migration Execution Status

- **Code Preparation:** Completed (`psycopg==3.3.9`, `psycopg-binary==3.3.9`, `dj-database-url==3.1.2`, `raw=True` signal guard, JSON data fixture export).
- **Target Render PostgreSQL Import (`infratrack_db`):** **Completed & Verified.**
  - Imported all `352` fixture objects from `backups/pre_deploy_20261208_105123/infratrack_backup.json` (`loaddata`) into Render PostgreSQL after all Django migrations (`accounts`, `admin`, `auth`, `contenttypes`, `projects`, `sessions`) were applied.
  - Reset `17` PostgreSQL primary-key sequences cleanly.
  - Verified exact row counts matching SQLite across all 12 models (`User: 9`, `UserProfile: 9`, `Project: 16`, `ProjectAssignment: 42`, `ScheduleActivity: 34`, `DailyProgressLog: 45`, `ActivityMatch: 41`, `ProgressReview: 37`, `ProjectDocument: 11`, `ActivityNotification: 35`, `NotificationReadReceipt: 5`, `ActivityHistory: 68`).
  - Verified all `9` users retain usable password hashes (`1` Admin, `2` Project Managers, `6` Site Supervisors) and verified non-null FK counts (`45/45` logs, `41/41` matches, `37/37` reviews).
- **Local SQLite (`db.sqlite3`) Status:** Untouched (`442368` bytes).

---

## 5. Syncing Existing Local Media Files to Persistent Storage

Database records (`11` `ProjectDocument` rows and cover image paths) are migrated into PostgreSQL. Once S3 / Cloudflare R2 credentials (`AWS_*` env vars) are added on Render, upload the `12` preserved files from `backups/pre_deploy_20261208_105123/media/` into the bucket using the built-in management command:

```bash
python manage.py sync_media_to_storage --dry-run
python manage.py sync_media_to_storage
```
