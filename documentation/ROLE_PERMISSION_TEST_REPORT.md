# InfraTrack Role-Based Permission Audit Report

**Roles Audited:** Admin (`admin`), Project Manager (`project_manager`), Site Supervisor (`site_supervisor`), plus Unauthenticated (Anonymous) access.

---

## 1. Server-Side Access Control Mechanisms

- `accounts.middleware.LoginRequiredMiddleware`: Enforces authentication globally on all internal routes (exempting only login, register, password reset, `/favicon.ico`, `/static/`, `/admin/`).
- `accounts.decorators.role_required(*allowed_roles)`: Server-side decorator enforcing role membership before executing view logic (`Admin`, `Project Manager`, `Site Supervisor`).
- `projects.models.ProjectQuerySet.for_user(user)`: Object-level scoping filtering projects by `manager`, `created_by`, active `ProjectAssignment`, or `supervisors` M2M (`all()` only for Admin).
- `infratrack.urls.protected_media_view` & `projects.views.document_download_view`: File-level authorization verifying `project__in=Project.objects.for_user(request.user)`.

---

## 2. Role & Cross-User Test Cases

| Test ID | Module | Requirement | Preconditions | Test Steps | Expected Result | Actual Result | Status | Severity | Evidence or Error Details |
|---|---|---|---|---|---|---|---|---|---|
| **RBAC-01** | Unauthenticated Guard | Logged-out visitor cannot access `/settings/`, `/dashboard/`, `/users/`, `/projects/`, `/media/...` | Anonymous HTTP client | 1. Send GET to internal URLs and protected `/media/...` paths | Redirected `302` to `/login/?next=...` | Verified across `test_internal_pages_protected_from_unauthenticated_access`, `test_cross_user_isolation_supervisor_links_and_smtp_failure_handling`, `test_protected_media_blocks_anonymous_and_unauthorized_users` | **PASS** | Critical | `accounts/middleware.py`, `accounts/tests.py`, `projects/tests.py` |
| **RBAC-02** | Cross-User Profile Edit (Supervisor → Admin) | Site Supervisor cannot edit or deactivate Admin profile via direct URL POST | Logged in Site Supervisor; Admin PK known | 1. POST `/users/<admin_pk>/edit/` with `full_name=Hacked`<br>2. POST `/users/<admin_pk>/toggle-active/` | Server rejects request via `@role_required(ADMIN)` and redirects to `/supervisor/dashboard/`; Admin unchanged | Passed (`test_cross_user_isolation_supervisor_links_and_smtp_failure_handling`, `test_non_admin_users_blocked_from_user_management`) | **PASS** | Critical | `accounts/views.py`, `accounts/tests.py` |
| **RBAC-03** | Role Escalation Prevention (PM / Supervisor) | PM or Supervisor cannot promote own role via `/settings/` or `/register/` | Logged in PM/Supervisor & anonymous registrant | 1. POST `/settings/` with `role=admin`, `is_superuser=true`, `is_staff=true`<br>2. POST `/register/` with `role=admin` | `/settings/` ignores injected fields; `/register/` rejects invalid role choice | Passed (`test_settings_post_cannot_escalate_role_or_flags`, `test_registration_rejects_admin_role_escalation`) | **PASS** | Critical | `accounts/forms.py`, `accounts/tests.py` |
| **RBAC-04** | PM Isolation From Admin User Management | PM cannot open `/users/`, `/users/create/`, `/users/<id>/`, or modify another user's role | Logged in PM | 1. GET/POST `/users/` and `/users/<sup_id>/edit/` as PM | Redirected cleanly to `/dashboard/` with permission warning | Passed in `test_non_admin_users_blocked_from_user_management` | **PASS** | Critical | `accounts/tests.py` |
| **RBAC-05** | Admin Self-Lockout Guard | Admin cannot self-deactivate or self-demote | Logged in Admin | 1. POST `/users/<admin_pk>/toggle-active/`<br>2. POST `/users/<admin_pk>/edit/` changing `role` | Error displayed; `is_active` stays `True` and `role` remains `admin` | Passed in `test_admin_cannot_self_deactivate_or_self_demote` | **PASS** | High | `accounts/forms.py`, `accounts/views.py`, `accounts/tests.py` |
| **RBAC-06** | Site Supervisor Project Detail Links (BUG-03) | Supervisor project detail hides Admin/PM-only navigation links | Assigned Site Supervisor viewing `/projects/<id>/` | 1. GET `/projects/<id>/` as Site Supervisor<br>2. Inspect top button and tabs | Shows `← Back to Dashboard` (`/supervisor/dashboard/`) and omits `/projects/` and `/reports/` tab | Passed (`test_cross_user_isolation_supervisor_links_and_smtp_failure_handling`) | **PASS** | Medium | `templates/projects/project_detail.html`, `accounts/tests.py` |
| **RBAC-07** | Object-Level Project & Document Isolation | Unassigned Supervisor cannot open project, progress review, or private `/media/...` file | Supervisor B not assigned to Project A | 1. GET `/projects/<id>/`, `/documents/<id>/download/`, `/media/...` as Supervisor B | HTTP `404` or permission redirect; zero unauthorized data leak | Passed in `EndToEndWorkflowTest`, `SupervisorDashboardTests`, `UploadDocumentsTests` | **PASS** | Critical | `projects/tests.py` |
