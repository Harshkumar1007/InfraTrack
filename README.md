# InfraTrack

**Intelligent Data Capture & Schedule-Linking Layer for Infrastructure Project Management: Real-Time Actual Progress Tracking (Planning-to-Execution Bridge)**

InfraTrack is a role-based Django web application that connects baseline infrastructure planning (`Project`, `ScheduleActivity`, `ProjectAssignment`) with real-world site execution (`DailyProgressLog`, `ProjectDocument`) through an intelligent schedule-linking and verification layer (`ActivityMatch`, `ProgressReview`).

---

## Key Features

### 1. Authentication & Role-Based Access Control (`accounts`)
- **Email or Username Login:** Custom `EmailOrUsernameBackend` supporting case-insensitive login, inactive-account blocking, and `Remember me` session persistence (`14 days` or browser session).
- **Self-Registration & Password Reset:** Public registration (`Project Manager` or `Site Supervisor` only—Admin escalation is blocked) and 1-hour time-limited password reset links.
- **Admin User Management (`/users/`):** Searchable, filterable user directory for creating, editing, role-assigning, and activating/deactivating accounts with self-demotion and self-lockout protections.

| Role | Scope & Permissions |
| :--- | :--- |
| **Admin** | System-wide visibility across all projects, dashboards, analytics, notifications, and User Management. |
| **Project Manager** | Scoped to managed, created, or assigned projects; manages WBS schedules, reviews uncertain activity matches, approves/rejects submissions, and exports CSV reports. |
| **Site Supervisor** | Strictly scoped to assigned projects and assigned/project-level activities; submits daily progress logs, uploads evidence, and tracks review status. |

### 2. Project & WBS Schedule Management (`projects`)
- **Project Lifecycle (`/projects/`):** Full CRUD for projects with client organization tracking, budgets, date constraints (`end_date >= start_date`), cover image uploads (`<= 5 MB`), and atomic `ProjectAssignment` synchronization preventing duplicates and safely deactivating removed members.
- **Construction Schedules (`/projects/<id>/`):** Weighted `ScheduleActivity` tasks with unique Activity IDs, planned quantities/units, date-bound validation, and supervisor-level assignment scoping.

### 3. Daily Progress Capture & Intelligent Schedule Linking (`projects/linking.py`)
- **Field Execution Capture (`/progress/submit/`):** Supervisors submit reporting dates, completed quantities, units, descriptions, delay remarks, and supporting photos/documents.
- **Intelligent Activity Linking:** Runs locally in Python without external paid AI APIs:
  - **Manual Selection:** Recorded as `MANUAL` (`1.0` confidence).
  - **Exact Activity ID Lookup:** Matches explicit `activity_id` / `wbs_code` tokens (`EXACT_ID`, `0.98–1.0` confidence).
  - **Text Similarity Matching:** Combines normalized token overlap and `difflib.SequenceMatcher` against activity names and descriptions (`TEXT_HIGH` when `>= 0.72` with `>= 0.12` lead; `TEXT_UNCERTAIN` for `0.32–0.71` or close ties; `UNMATCHED` below `0.32`).
- **Approval Gating:** Uncertain (`needs_review=True`), unreviewed (`submitted`), and `rejected` logs never inflate official actual progress until reviewed and approved by an authorized manager.

### 4. Dashboards, Analytics & CSV Reporting (`dashboard`, `projects`)
- **Main & Supervisor Dashboards:** Portfolio KPIs and delayed project alerts for Admins/PMs (`/dashboard/`); assigned tasks, quick actions, and submission tracking for Site Supervisors (`/supervisor/dashboard/`).
- **Analytics & S-Curve Reporting (`/reports/`):** Weight-normalized planned-vs.-actual progress rollups, Chart.js visualizations (Completion Doughnut, Planned vs. Actual Bar, Activity Status Doughnut, and Line S-Curve), and CSV export (`/reports/export/`).

### 5. Document Management & Notifications (`projects`)
- **Evidence Repository (`/documents/upload/`):** Validates document extensions (`.pdf`, `.doc`, `.docx`, `.xls`, `.xlsx`, `.csv`, `.txt`, `.jpg`, `.jpeg`, `.png`, `.webp`) and size (`<= 10 MB`), linking files to projects, activities, or daily progress logs with permission-checked `FileResponse` downloads.
- **Notifications & Activity Feed (`/notifications/`):** Database-backed notifications (`ActivityNotification`) with per-user read tracking (`NotificationReadReceipt`) and deep links to related projects, activities, and progress records.

---

## System Data Flow

```mermaid
flowchart TD
    Sup["Site Supervisor"] -->|"Submit Qty, Description & Photos"| Capture["Daily Progress & Intelligent Linking"]
    Schedule[("Schedule Activities")] -->|"Candidate IDs & Descriptions"| Capture
    Capture -->|"Log + Match Confidence"| Logs[("Daily Progress & Matches")]
    Capture -->|"Validated Evidence"| Docs[("Project Documents")]
    PM["Project Manager"] -->|"Review Uncertain Match & Approve/Reject"| Review["Verification & Weighted Rollup"]
    Logs <-->|"Status & Audit History"| Review
    Schedule -->|"Weights & Planned Baselines"| Review
    Review -->|"Approved Metrics"| Analytics["Dashboards, Chart.js Analytics & CSV"]
```

---

## Project Structure

```text
.
├── accounts/          # Custom User model, UserProfile, EmailOrUsernameBackend, auth & user management
├── dashboard/         # Role-based dashboards (Admin/PM overview and Site Supervisor workspace)
├── docs/              # Local design assets, DFDs, SRS report, and reference UI mockups (`docs/mockups/`)
├── documentation/     # Test summaries, user guides, PostgreSQL migration & Render deployment docs
├── infratrack/        # Django settings, root URL routing, WSGI/ASGI entrypoints
├── projects/          # Core models, intelligent linking engine, services, forms, views & tests
├── static/            # Local CSS, JS, and bundled Chart.js (v4.4.7) assets
├── templates/         # HTML templates across all 13 UI workflows
├── .env.example       # Environment variable template (safe placeholders only)
├── Procfile           # Gunicorn web process definition for Render
├── build.sh           # Render build script (pip install, collectstatic, migrate)
├── manage.py
├── render.yaml        # Render Blueprint (Web Service + Managed PostgreSQL)
└── requirements.txt
```

---

## Tech Stack

- **Backend:** Python 3.14, Django 6.1.4, Gunicorn, WhiteNoise
- **Database:** PostgreSQL (`psycopg` + `dj-database-url`) in production; SQLite (`db.sqlite3`) local fallback
- **Media & Charts:** `django-storages` + `boto3` (S3/Cloudflare R2 persistent storage), Pillow 13.0.0, Chart.js 4.4.7 (served locally from `static/js/chart.umd.min.js`)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript

---

## Local Setup

1. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows PowerShell
   .\.venv\Scripts\Activate.ps1
   # macOS / Linux
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Apply database migrations:**
   ```bash
   python manage.py migrate
   ```

4. **Create an Administrator account (optional) and start the server:**
   ```bash
   python manage.py createsuperuser
   python manage.py runserver
   ```
   Open `http://127.0.0.1:8000/login/` in your browser.

5. **Run checks and the test suite:**
   ```bash
   python manage.py check
   python manage.py test
   ```

---

## Production & Render Deployment Notes

`infratrack/settings.py` supports environment-based production configuration (`DEBUG=False`, `SECRET_KEY`, `DATABASE_URL` or `DB_ENGINE=postgresql`, WhiteNoise static files, HTTPS/HSTS security headers, SMTP mailers, and S3-compatible media storage via `AWS_STORAGE_BUCKET_NAME`), while keeping SQLite (`db.sqlite3`) as the local development fallback. See [documentation/DEPLOYMENT_INSTRUCTIONS.md](documentation/DEPLOYMENT_INSTRUCTIONS.md) for Render deployment steps.
