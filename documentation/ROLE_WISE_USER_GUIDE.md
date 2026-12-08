# InfraTrack — Role-Wise User Guide

This guide explains every page, sidebar item, button, form field (compulsory vs. optional), real-world input example, database effect, and cross-role connection in **InfraTrack** across **Admin**, **Project Manager**, and **Site Supervisor**.

---

## 1. Authentication Pages (All Roles Before Sign-In)

### 1.1 Login Page (`/login/`)
- **Who can access:** Unauthenticated visitors (logged-in users are redirected to their role dashboard).
- **Purpose:** Verify identity using email address or username and start a role-scoped session.
- **Form Fields:**
  - `Email Address or Username` *(Compulsory)* — e.g., `st01@gmail.com` or `pm01`
  - `Password` *(Compulsory)* — e.g., `st01` *(eye toggle icon shows/hides characters)*
  - `Remember me` *(Optional checkbox)* — keeps session for 14 days when checked, or expires on browser close when unchecked
- **Buttons & Links:** **Login** button (submits POST), **Forgot Password?** (`/forgot-password/`), **Register** (`/register/`).
- **After Submitting:** Redirects **Admin** and **Project Manager** to `/dashboard/`, and **Site Supervisor** to `/supervisor/dashboard/`.

### 1.2 Registration Page (`/register/`)
- **Who can access:** Unauthenticated visitors.
- **Purpose:** Self-register a **Project Manager** or **Site Supervisor** account (`Admin` cannot be self-assigned).
- **Form Fields:**
  - `Full Name` *(Compulsory)* — e.g., `Riya Engineer`
  - `Email Address` *(Compulsory, unique)* — e.g., `riya.eng@example.com`
  - `Username` *(Compulsory, unique)* — e.g., `riya_eng`
  - `Role` *(Compulsory dropdown: `Site Supervisor` or `Project Manager`)*
  - `Password` *(Compulsory)* & `Confirm Password` *(Compulsory)*
- **Database & Cross-Role Effect:** Creates `accounts.User` (hashed PBKDF2 password, `is_staff=False`, `is_superuser=False`), auto-creates `UserProfile`, logs `ActivityHistory` (`CREATE`), and emits a `SYSTEM` `ActivityNotification`.

### 1.3 Forgot Password (`/forgot-password/`)
- **Who can access:** Unauthenticated visitors.
- **Form Fields:** `Email Address` *(Compulsory)* -> sends time-limited reset link (1 hour) -> **Set New Password** form (`/reset/<uidb64>/<token>/`) with `New Password` and `Confirm New Password`.

---

## 2. Admin Portal

### Sidebar Options for Admin
1. **Dashboard** (`/dashboard/`)
2. **Projects** (`/projects/`)
3. **Reports** (`/reports/`)
4. **Notifications** (`/notifications/`) — includes unread count badge
5. **Settings** (`/settings/`)
6. **User Management** (`/users/`) — **exclusive to Admin**
7. **Logout** (`/logout/`, POST button)

### Admin Pages & Forms
- **Main Dashboard (`/dashboard/`):** Same portfolio KPIs, charts, delayed alerts, and project summary as Project Manager, across **all** projects in the system, plus the Operational Summary bar showing **Registered Users**, **Pending Progress Reviews**, and **Activities breakdown**.
- **User Management (`/users/`):**
  - Search bar (`name, username, or email`), `Role` dropdown (`All Roles`, `Admin`, `Project Manager`, `Site Supervisor`), `Status` dropdown (`All Statuses`, `Active`, `Inactive`), **Apply** / **Reset** buttons, and **+ Add User** button (`/users/create/`).
  - Table actions per user: **View** (`/users/<pk>/` — shows user profile + managed/supervised projects), **Edit** (`/users/<pk>/edit/`), and **Activate / Deactivate** (`/users/<pk>/toggle-active/` — opens POST confirmation page).
  - **Add / Edit User Form (`/users/create/`, `/users/<pk>/edit/`):**
    - `Full Name` *(Compulsory)*, `Username` *(Compulsory)*, `Email Address` *(Compulsory)*, `Assigned Role` *(Compulsory: Admin / Project Manager / Site Supervisor)*, `Phone` *(Optional)*, `Department` *(Optional)*, `Employee ID` *(Optional)*, `Organization` *(Optional)*, `Designation` *(Optional)*, `Active Account` *(Optional checkbox)*. On Create only: `Password` and `Confirm Password` *(Compulsory)*. Passwords are never exposed when editing.
    - *Safety:* Admin cannot deactivate or demote their own account.
- **Projects / Analytics / Notifications:** Admin has full read/manage access across all projects, schedules, documents, progress approvals, analytics/CSV exports, and system-wide audit notifications/history. *(Note: `ActivityHistory` has no edit or delete UI for any user, preserving audit integrity.)*

---

## 3. Project Manager Portal

### Sidebar Options for Project Manager
`Dashboard`, `Projects`, `Reports`, `Notifications`, `Settings`, `Logout` *(User Management is hidden and blocked).*

### 3.1 Main Dashboard (`/dashboard/`)
- **Displays:** Filter bar (`Project`, `From Date`, `To Date`), delayed project alert banner, 4 KPI cards (`Total Projects`, `On Track`, `Delayed`, `Completion %`), Operational Summary strip (`Pending Progress Reviews`, `Activities` breakdown), `Project Progress` Chart.js donut, `Recent Activity` feed, `Planned vs. Actual Execution Progress` Chart.js bar chart, and `Project Summary` table.

### 3.2 Projects Listing (`/projects/`) & Create/Edit Project (`/projects/create/`, `/projects/<pk>/edit/`)
- **Projects Listing:** Search (`name, code, or location`), filters (`Status`, `Health`, `Location`, `Sort`), **Apply** / **Reset**, **+ Create Project**, and per-row View / Edit / Delete (Delete is only permitted for Admins or the PM who created the project).
- **Create / Edit Project Form:**
  - `Project Name` *(Compulsory)* — e.g., `City Water Pipeline Project`
  - `Project Code` *(Compulsory, unique uppercase)* — e.g., `CWP-2026`
  - `Description` *(Optional)*
  - `Client / Organization` *(Optional)* — e.g., `Municipal Corporation`
  - `Location` *(Optional)* — e.g., `Zone 4 Trunk Line`
  - `Project Status` *(Compulsory)* — `Planning`, `Active`, `On Hold`, `Completed`
  - `Start Date` *(Compulsory)* & `End Date (Expected Completion)` *(Compulsory, must be >= Start Date)*
  - `Budget` *(Optional, >= 0)*
  - `Project Manager` *(Optional dropdown of active Admin/PM users; defaults to creator for PMs)*
  - `Assigned Site Supervisors` *(Optional multi-select of active `Site Supervisor` users)*
  - `Cover Image` *(Optional `<= 5 MB` image)*
- **Database & Cross-Role Effect:** Saves `Project`, atomically syncs `ProjectAssignment` rows (`sync_project_assignments` prevents duplicates and marks removed users `is_active=False`), records `ActivityHistory` (`CREATE`/`UPDATE`/`ASSIGN`), notifies newly assigned members, and grants assigned supervisors immediate dashboard access.

### 3.3 Project Details & Schedule Management (`/projects/<pk>/`)
- **4 Navigation Tabs:** `Overview`, `Schedule` (default), `Progress` (shows review queue badge), `Reports` (opens `/reports/?project=<pk>`).
- **Buttons:** `Edit Project`, `+ Add Activity` (`/projects/<pk>/activities/create/`), `<- All Projects`, `+ Upload Document`.
- **Add / Edit Schedule Activity Form (`/projects/<pk>/activities/create/`, `.../edit/`):**
  - `Unique Activity ID` *(Optional — auto-generated like `CWP-A001` if blank)*
  - `Activity Name` *(Compulsory)* — e.g., `Pipe Laying`
  - `Description` *(Optional)* — e.g., `300mm DI pipe laying and jointing`
  - `Planned Start Date` *(Compulsory, >= project `start_date`)*
  - `Planned End Date` *(Compulsory, >= `planned_start` and <= project `end_date`)*
  - `Planned Quantity` *(Optional numeric >= 0, defaults to `100.00`)* — e.g., `1000`
  - `Unit of Measurement` *(Optional, defaults to `%`)* — e.g., `m`, `m3`, `piles`
  - `Schedule Weight` *(Compulsory numeric > 0)* — e.g., `50`
  - `Assigned Site Supervisor` *(Optional dropdown restricted strictly to active supervisors assigned to this project)*
  - *Feature Gap Note:* InfraTrack does **not** currently implement hierarchical WBS parent activities (`parent` FK) or activity `dependencies` links in the database or form (`wbs_code` is a flat identifier).
- **Progress Tab (`?tab=progress`):**
  - Displays **Uncertain Schedule Matches Pending Review** banner whenever logs have `needs_review=True`. Shows captured text/ID, suggested activity, confidence %, dropdown of project activities, and **Confirm Link** button (`progress_link_review_view`).
  - Displays **Daily Progress Records** table with linked activity, candidate `ActivityMatch` scores, evidence download links, status, `reviewer_remarks`, and inline **Remarks + Approve / Reject** forms for logs where `status == 'submitted'` and link is verified (`needs_review=False`).

### 3.4 Progress Analytics & Reports (`/reports/`, `/reports/export/`)
- **Filters:** `Project`, `From Date`, `To Date`, **Apply Filters**, **Reset**, and **Export CSV** (`/reports/export/`).
- **Visuals & Tables:** 4 KPI cards (`Overall Planned`, `Approved Actual`, `Schedule Variance`, `Delayed Activities`), `Planned vs Actual Progress` Line S-Curve (`Chart.js`), `Activity Status` Doughnut (`Chart.js`), `Delayed Activities` table, `Project-Wise Progress` table, `Activity-Wise Progress` table, and `Progress Submission History` with inline `Remarks (optional)` + **Approve** and `Rejection reason` + **Reject** buttons.
- **Database Effect of Approval/Rejection:** Updates `DailyProgressLog.status` + `reviewer_remarks`, inserts `ProgressReview`, logs `ActivityHistory` (`APPROVE`/`REJECT`), sends `ActivityNotification` to the submitting supervisor, and immediately updates `Approved Actual %` across Analytics, Main Dashboard, and Supervisor Dashboard. Duplicate replays on an already-approved submission are ignored.

---

## 4. Site Supervisor Portal — Complete Step-by-Step Guide

When a **Site Supervisor** logs in at `/login/`, InfraTrack redirects them to `/supervisor/dashboard/`.

### Sidebar Options Shown to a Site Supervisor
1. **Dashboard** (`/supervisor/dashboard/`) — Supervisor home workspace (assigned tasks, submissions, projects).
2. **Submit Progress** (`/progress/submit/`) — Form to report daily completed quantities and upload evidence.
3. **Upload Documents** (`/documents/upload/`) — Form and list for project/activity/progress documents and photos.
4. **Notifications** (`/notifications/`) — Notification feed (with unread count badge) + Activity History audit trail.
5. **Settings** (`/settings/`) — Profile & contact editor (`Full Name`, `Email`, `Phone`, `Department`, `Employee ID`, `Organization`, `Designation`, `Bio`; Role cannot be changed).
6. **Logout** (`/logout/`) — Ends session securely.

*(Note: `My Projects`, `Assigned Activities`, and `Submission History` are accessed directly from the Supervisor Dashboard and Project Details rather than separate sidebar links.)*

---

### 4.1 Site Supervisor Dashboard (`/supervisor/dashboard/`)
- **What it means & why the supervisor needs it:** Central field hub showing only projects and tasks assigned to the supervisor.
- **What information appears:**
  1. **3 Quick Action Tiles:**
     - **Submit Progress** -> opens `/progress/submit/`
     - **Upload Documents** -> opens `/documents/upload/`
     - **View History** -> opens `/progress/history/`, displaying `X pending review • Y approved • Z rejected`
  2. **Recent Submissions table:** Last 10 submissions (`Date`, `Project` link, `Linked Activity`, `Quantity`, `Status` pill).
  3. **Today's Scheduled Activities / Assigned Activities panel:**
     - By default shows active-today and overdue open activities (`Today's Scheduled Activities`).
     - Includes an **Assigned Activities Filter Bar** (`Project`, `Status` = `Not Started`/`In Progress`/`Completed`/`Delayed`, `From Date`, `To Date`, **Filter** / **Reset** buttons) to inspect any assigned activity along with `Planned / Approved Qty` and a **Log Progress** quick link (`?project=<id>&activity=<id>`).
  4. **Notifications & Pending card:** Latest 5 project-scoped notifications + **All ->** link (`/notifications/`).
  5. **My Assigned Projects table:** Lists assigned projects with `Project` link (opens `/projects/<id>/`), `Manager` name, `Location`, `Deadline`, `Status` health pill, `Progress %`, and **Schedule** / **Submit** quick links.

### 4.2 Viewing Assigned Project & Schedule Details (`/projects/<pk>/`)
- Clicking any project name or **Schedule** opens **Project Details** (read-only for Supervisors—no Edit Project, Delete Project, or Add/Edit/Delete Activity buttons appear).
- Shows `Overview` (dates, manager, client, assigned supervisors, budget, progress bar), `Schedule` (activities assigned to this supervisor or open to all project supervisors, hidden from other supervisors' private tasks), `Progress` (daily logs table showing evidence links and manager review remarks), and `Project Documents` (Download and Delete if uploaded by this supervisor).

### 4.3 Submitting Daily Progress (`/progress/submit/`)
- **Why the supervisor needs it:** Reports actual daily construction quantities and site issues to keep project progress accurate without modifying schedules directly.
- **Form Fields & Examples:**
  1. `Select Project` *(Compulsory dropdown — only assigned projects)* — e.g., `CWP-2026 - City Water Pipeline Project`
  2. `Select Activity` *(Optional dropdown — dynamically filtered to chosen project; leave on `Auto-detect via Activity ID / Description` to let InfraTrack link automatically)* — e.g., `Pipe Laying` or Auto-detect
  3. `Reporting Date` *(Compulsory date, defaults to today)* — e.g., `2026-12-08`
  4. `Activity ID / Reference (Optional)` *(Optional text)* — e.g., `CWP-A02`
  5. `Completed Quantity` *(Compulsory numeric >= 0; must be > 0 unless Progress Increment is > 0)* — e.g., `120` *(page displays live planned quantity hint & `Progress (Auto)` bar)*
  6. `Unit of Measurement` *(Optional — auto-fills from selected activity's unit if left blank)* — e.g., `m`
  7. `Work Completed Description` *(Compulsory textarea)* — e.g., `"Completed 120m of 300mm DI pipe laying near chainage 2+400."` *(Note: InfraTrack does not have a separate `location`/`chainage` field—chainage is entered in this description.)*
  8. `Remarks (Delays or Site Issues)` *(Optional textarea)* — e.g., `"Dewatering pump running near trench joint."`
  9. `Workforce Count` *(Optional integer >= 0)* — e.g., `12`
  10. `Weather Conditions` *(Optional text)* — e.g., `Clear`
  11. `Upload Photos / Supporting Documents (Optional)` *(Optional multi-file upload, max `10 MB` per non-empty file; `.pdf`, `.doc`, `.docx`, `.xls`, `.xlsx`, `.csv`, `.txt`, `.jpg`, `.jpeg`, `.png`, `.webp`)*
- **What happens after clicking `Submit Progress`:**
  1. Saves `DailyProgressLog` with `status = 'submitted'` (`Pending Review`). **It is NOT auto-approved.**
  2. Runs manual or intelligent linking (`link_progress_to_activity`), saving `ActivityMatch` candidate rows and flagging uncertain/unmatched records with `needs_review = True`.
  3. Saves any attached files as `ProjectDocument` records linked to the project, activity, and progress log.
  4. Writes an `ActivityHistory` (`SUBMIT`) entry and creates an `ActivityNotification` (`PROGRESS` or `ALERT` if link needs review) visible to the Project Manager and Admin.

### 4.4 Viewing Progress Submission History (`/progress/history/`)
- **How to open:** Click **View History** tile or **Full History ->** on the Supervisor Dashboard.
- **Columns displayed:** `Report Date`, `Project`, `Description`, `Matched Activity` (`Needs Review` badge if unconfirmed), `Quantity`, `Status` (`Pending Review`, `Approved`, `Rejected`, etc.), `Manager Remarks` (`reviewer_remarks`), and `Submitted On` (`created_at`).

### 4.5 Uploading & Managing Documents (`/documents/upload/`)
- **Why the supervisor needs it:** Upload standalone site evidence (photos, blueprints, daily logs, measurement sheets, safety checklists) or attach additional evidence to an earlier daily submission, and download/delete files.
- **Form Fields & Examples:**
  1. `Project` *(Compulsory dropdown — assigned projects only)* — e.g., `City Water Pipeline Project`
  2. `Document Type` *(Compulsory dropdown)* — `Site Report`, `Site Photo`, `Inspection Report`, `Drawing / Blueprint`, `Safety Checklist`, `Other Document`
  3. `Related Schedule Activity (Optional)` — dynamically filtered to the selected project
  4. `Related Daily Progress Record (Optional)` — dynamically filtered to the selected project
  5. `Document Title` *(Optional — auto-fills with uploaded filename if left blank)* — e.g., `Chainage 2+400 Inspection Sheet`
  6. `Select File` *(Compulsory — non-empty file, <= 10 MB, allowed extensions only)*
  7. `Description` *(Optional textarea)* — e.g., `"Pressure and bedding verification checklist."`
- **Database & Permission Behavior:**
  - Creates `ProjectDocument`, logs `ActivityHistory` (`UPLOAD`), and sends an `ActivityNotification`.
  - Uploaded table below the form provides **Download** (`/documents/<id>/download/`) and **Delete** (`/documents/<id>/delete/` — supervisors can only delete files they uploaded themselves; managers/admins can delete project documents). Direct `/media/...` URLs are protected by `protected_media_view` and return `404` to unauthorized users.

### 4.6 Notifications (`/notifications/`) & Profile (`/settings/`)
- **Notifications (`/notifications/`):** Filter by `Notification Type`, `Read Status`, `From Date`, `To Date`; click **View Progress** / **View Activity** / **View Project** deep links; click **Mark Read** or **Mark All Read** (`NotificationReadReceipt`); and inspect the **Recent System & Project Activity History** section below.
- **Settings (`/settings/`):** Edit `Full Name`, `Email Address`, `Phone`, `Department`, `Employee ID`, `Organization`, `Designation`, and `Bio / Notes`, then click **Save Profile**. Role and account permissions remain strictly read-only.
