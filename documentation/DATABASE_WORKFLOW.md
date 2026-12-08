# InfraTrack — Database Workflow & Data Lifecycle

This document explains how data is stored and flows across the core InfraTrack models (`accounts.User`, `accounts.UserProfile`, `projects.Project`, `projects.ProjectAssignment`, `projects.ScheduleActivity`, `projects.DailyProgressLog`, `projects.ActivityMatch`, `projects.ProgressReview`, `projects.ProjectDocument`, `projects.ActivityNotification`, `projects.NotificationReadReceipt`, and `projects.ActivityHistory`).

---

## 1. Entity Relationship Overview

```text
User (1) ── (1) UserProfile
  │
  ├── manages / creates ──▶ Project (1)
  │                           ├── ProjectAssignment (Project + User + role_on_project + is_active)
  │                           ├── ScheduleActivity (unique activity_id, weight, planned_quantity, unit, assigned_supervisor)
  │                           ├── DailyProgressLog (alias: DailyProgress)
  │                           │      ├── ActivityMatch (ranked candidate ScheduleActivity matches + confidence)
  │                           │      ├── ProgressReview (audit trail of link review, approve, reject)
  │                           │      └── ProjectDocument (optional link to project, activity, progress_log)
  │                           ├── ActivityNotification (alias: Notification) ──▶ NotificationReadReceipt (per-user read tracking)
  │                           └── ActivityHistory (immutable audit trail of creates, updates, deletes, reviews)
```

---

## 2. Core Database Models & Key Fields

| Model | App | Key Fields & Constraints |
| :--- | :--- | :--- |
| **`User`** | `accounts` | `username`, `email` (unique, lowercased on save), `role` (`admin`, `project_manager`, `site_supervisor`), `first_name`, `last_name`, `phone`, `department`, `is_active`, `is_staff`, `is_superuser`. |
| **`UserProfile`** | `accounts` | `user` (`OneToOneField`), `employee_id`, `organization`, `designation`, `bio`. Auto-created on `User` creation via `ensure_user_profile` (`post_save` signal). |
| **`Project`** | `projects` | `code` (unique uppercase), `name`, `client_organization`, `location`, `description`, `status` (`planning`, `active`, `on_hold`, `completed`), `start_date`, `end_date` (`CheckConstraint: end_date >= start_date`), `budget`, `cover_image`, `manager` (FK), `supervisors` (M2M), `created_by` (FK). |
| **`ProjectAssignment`** | `projects` | `project`, `user`, `role_on_project` (`manager`, `supervisor`), `assigned_by`, `is_active`, `assigned_at`. `UniqueConstraint` on `(project, user, role_on_project)`. |
| **`ScheduleActivity`** | `projects` | `project` (FK), `activity_id` (unique uppercase, auto-generated `<CODE>-A001` if blank), `wbs_code`, `name`, `description`, `planned_start`, `planned_end` (`CheckConstraint: planned_end >= planned_start`), `weight`, `planned_quantity`, `unit`, `assigned_supervisor` (FK to `User`). |
| **`DailyProgressLog`** | `projects` | `project`, `activity` (FK, nullable), `suggested_activity` (FK, nullable), `submitted_by`, `report_date`, `quantity_completed`, `unit`, `progress_increment`, `workforce_count`, `weather_condition`, `work_description`, `delay_remarks`, `notes`, `raw_activity_text`, `match_confidence`, `match_method`, `needs_review`, `reviewed_by`, `reviewed_at`, `reviewer_remarks`, `status` (`submitted`, `match_suggested`, `awaiting_review`, `approved`, `rejected`). |
| **`ActivityMatch`** | `projects` | `progress_log`, `suggested_activity`, `confidence_score`, `match_method`, `rank`, `is_selected`, `reason`. `UniqueConstraint` on `(progress_log, suggested_activity)`. |
| **`ProgressReview`** | `projects` | `progress_log`, `reviewer`, `previous_status`, `new_status`, `assigned_activity`, `remarks`, `reviewed_at`. |
| **`ProjectDocument`** | `projects` | `project`, `activity` (optional), `progress_log` (optional), `uploaded_by`, `title`, `document_type`, `file` (`projects/documents/`), `file_size`, `content_type`, `notes`. |
| **`ActivityNotification`** | `projects` | `project`, `activity`, `progress_log`, `actor`, `recipient` (null for shared project-wide events, or specific user), `category`, `title`, `message`, `is_read`, `read_at`. |
| **`NotificationReadReceipt`** | `projects` | `notification`, `user`, `read_at`. `unique_together = ('notification', 'user')`. Ensures marking a shared notification read only updates the current user's unread state. |
| **`ActivityHistory`** | `projects` | `user`, `project`, `entity_type`, `entity_id`, `action` (`create`, `update`, `delete`, `assign`, `submit`, `review`, `approve`, `reject`, `upload`), `summary`, `metadata` (`JSONField`), `created_at`. |

---

## 3. Step-by-Step Data Flow Across Workflows

1. **User Registration / Admin User Creation:**
   - Creating a `User` hashes the password via PBKDF2, fires `ensure_user_profile` to create `UserProfile`, creates an `ActivityHistory` (`create`) record, and creates an `ActivityNotification` (`system`).
   - Deactivating a user sets `User.is_active = False`, logs `ActivityHistory` (`update`), notifies the user, and blocks future logins at both `EmailOrUsernameBackend` and `LoginForm`.

2. **Project Creation & Team Assignment:**
   - Saving a `Project` in `project_create_view` / `project_edit_view` invokes `sync_project_assignments()` inside `transaction.atomic()`.
   - Existing `ProjectAssignment` rows for removed managers/supervisors are deactivated (`is_active=False`) instead of deleted; added/returning users are created or reactivated without duplicates (`UniqueConstraint`).
   - Creates `ActivityHistory` (`create`/`update` + `assign`), user-targeted `ActivityNotification` alerts, and triggers `emit_approaching_deadline_alerts()` if the project ends within 7 days.

3. **Schedule Activity Planning:**
   - Authorized managers/admins create `ScheduleActivity` tasks restricted to active supervisors assigned to that project (`project.get_active_supervisors()`).
   - Writes `ActivityHistory` (`create`/`update`/`delete`) and notifies the assigned supervisor (`SCHEDULE`).

4. **Daily Progress Capture & Intelligent Schedule Linking:**
   - When a supervisor submits `/progress/submit/`, `DailyProgressLog` is created with `status = 'submitted'` (`Pending Review`). It is **never** auto-approved.
   - If an activity is chosen manually: `match_method = 'manual'`, `match_confidence = 1.0`, `needs_review = False`, and 1 selected `ActivityMatch` row is saved.
   - If `activity` is left blank: `link_progress_to_activity()` inspects exact `activity_id`/`wbs_code` first (`0.98–1.0`), then computes normalized token overlap + `SequenceMatcher` similarity (`>= 0.72` with `>= 0.12` lead = `text_high`; `0.32–0.71` or close tie = `text_uncertain` with `needs_review=True`; `< 0.32` = `unmatched` with `needs_review=True`). Up to 3 ranked `ActivityMatch` rows are stored.
   - Any attached `supporting_files` create `ProjectDocument` records linked to `project`, `activity`, and `progress_log`.
   - Creates `ActivityHistory` (`submit`) and `ActivityNotification` (`PROGRESS` or `ALERT`).

5. **Manager Review, Approval & Progress Calculation:**
   - Uncertain links (`needs_review=True`) must first be confirmed/reassigned via `progress_link_review_view`, which clears `needs_review`, updates `ActivityMatch.is_selected`, writes a `ProgressReview` row, and logs `ActivityHistory` (`review`).
   - Approving or rejecting via `progress_log_status_view` updates `DailyProgressLog.status` and `reviewer_remarks`, inserts a `ProgressReview` row, logs `ActivityHistory` (`approve`/`reject`), and sends a targeted `ActivityNotification` to `submitted_by`. Duplicate approvals on an already-approved entry are ignored idempotently.
   - **Analytics Rollup Guard (`DailyProgressLog.is_counted_for_actual()`):** Only logs where `status == 'approved'` AND `needs_review == False` contribute to `ScheduleActivity.actual_percent_in_range()`, `Project.calculate_actual_progress()`, S-curve time series, and CSV exports. Pending, uncertain, and rejected entries are strictly excluded.

6. **Document Upload, Download & Authorization:**
   - Uploaded documents store metadata (`file_size`, `content_type`, `uploaded_by`) on `ProjectDocument`, log `ActivityHistory` (`upload`), and notify `ActivityNotification`.
   - Both `/documents/<pk>/download/` (`document_download_view`) and direct `/media/...` requests (`protected_media_view`) enforce authentication and `Project.objects.for_user(request.user)` before streaming files.
