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
- **Target Render PostgreSQL Import:** **Pending** until the Render PostgreSQL instance (`infratrack-db`) is created on Render.
- **Note on Local PostgreSQL:** Local PostgreSQL could not be provisioned automatically because local `postgres` authentication failed with `FATAL: password authentication failed` (credentials are never guessed or bypassed). Render's managed PostgreSQL (`infratrack-db`) avoids local host credential setup completely.

---

## 5. Safe Import Procedure for Render PostgreSQL

Once Render runs `python manage.py migrate --no-input` during `build.sh`:

1. To start clean with fresh accounts: skip fixture import and run `python manage.py createsuperuser` in Render Shell.
2. To migrate all existing SQLite rows above into Render PostgreSQL:
   - Upload `backups/pre_deploy_20261208_105123/media/` contents to your S3/R2 bucket under the exact `projects/covers/...` and `projects/documents/...` keys.
   - Connect via Render Shell (or run against the **External Database URL** temporarily from your local machine):
     ```bash
     python manage.py loaddata backups/pre_deploy_20261208_105123/infratrack_backup.json
     ```
   - Reset PostgreSQL primary-key sequences (Django generates exact SQL via `sqlsequencereset`):
     ```bash
     python manage.py sqlsequencereset accounts projects | python manage.py dbshell
     ```
   - Compare live PostgreSQL model row counts against the SQLite table in Section 2 before enabling traffic.
