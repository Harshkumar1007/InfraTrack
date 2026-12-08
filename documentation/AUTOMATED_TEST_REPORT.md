# InfraTrack Automated Test Report

**Execution Command:** `python manage.py test --verbosity 1`  
**Original Baseline Before Master QA Fixes:** `117/117` passed (`73.607s`)  
**Final Post-Fix Run:** **`122/122` passed (`194.269s`, `0` failures, `0` skipped, `0` errors)**

---

## 1. Suite Breakdown

| App Module | Test File | Test Count | Status | Key Coverage Areas |
|---|---|---:|---|---|
| `accounts` | `accounts/tests.py` | **40** | **PASS** | Login (username/email, inactive blocking, Remember Me, `next` retry persistence), Registration, Forgot Password + SMTP failure handling, User Management CRUD & self-protection, Signal `raw=True` safety, Profile validation (required email, unique email, international phone, XSS escaping), In-app Password Change + session hash preservation, E2E Admin/PM/Supervisor profile consistency |
| `dashboard` | `dashboard/tests.py` | **14** | **PASS** | Admin/PM dashboard scoping, KPI counts, reversed/invalid date handling, Chart.js JSON context, Site Supervisor dashboard scoping, unread read-receipts |
| `projects` | `projects/tests.py` | **68** | **PASS** | Project CRUD, WBS Schedule Activities, `EXACT_ID` & `TEXT_*` linking engine, manager review/approve/reject audit trail, weighted progress & S-curve CSV export, protected media downloads, S3 `NoSuchKey` `404` mapping, `sync_media_to_storage`, `/favicon.ico` redirect |
| **Total** | — | **122** | **PASS** | **100% of 122 Django unit & integration tests passing** |

---

## 2. Newly Added Automated Tests (`+5` Over Baseline)

| Test ID | Test Method (`accounts.tests.DeepProfileAndSettingsAuditTests`) | Requirement Covered | Preconditions | Test Steps | Expected Result | Actual Result | Status | Severity | Evidence or Error Details |
|---|---|---|---|---|---|---|---|---|---|
| **AUTO-01** | `test_signal_creates_single_profile_and_skips_raw` | `UserProfile` 1:1 auto-creation & `raw=True` fixture guard | Isolated test DB | 1. Inspect created profiles for Admin/PM/Sup<br>2. Call `ensure_user_profile(..., raw=True)` | Each user has `1` profile; `raw=True` creates none | Passed cleanly | **PASS** | High | `accounts/tests.py` |
| **AUTO-02** | `test_profile_settings_validation_required_duplicate_phone_and_xss` | Required email, duplicate email rejection, international phone regex, XSS escaping | Logged in PM | 1. POST blank email, duplicate uppercase email, invalid phone, then `+91 98765-43210` + `<script>` payload | Invalid inputs rejected with clear field errors; XSS escaped cleanly | Passed cleanly | **PASS** | High | `accounts/tests.py` |
| **AUTO-03** | `test_in_app_password_change_validation_and_session_persistence` | `InfraPasswordChangeForm` validation, `update_session_auth_hash`, audit log, login rotation | Logged in Supervisor | 1. Test wrong current password & mismatched confirmation<br>2. Change password cleanly<br>3. Verify active session & old/new login | Invalid inputs blocked; valid update preserves active session, logs `ActivityHistory`, invalidates old password | Passed cleanly | **PASS** | Critical | `accounts/tests.py` |
| **AUTO-04** | `test_end_to_end_profile_consistency_for_all_three_roles` | E2E profile + password + header + `user_detail` workflow for Admin, PM, Supervisor | Active accounts of all 3 roles | 1. Run full edit + header check + password change + re-login per role<br>2. Inspect Admin `/users/<sup_id>/` | All 3 roles update/persist cleanly; Admin sees updated extended `UserProfile` fields | Passed cleanly | **PASS** | Critical | `accounts/tests.py` |
| **AUTO-05** | `test_cross_user_isolation_supervisor_links_and_smtp_failure_handling` | Anonymous redirect, login `next` retry, cross-user RBAC, BUG-03 supervisor links, BUG-05 SMTP fallback | Anonymous, Supervisor, Admin | 1. Check `/settings/` anon redirect & login retry<br>2. Attempt `/users/<admin>/edit/` as Sup<br>3. Check `project_detail` links as Sup<br>4. Mock `SMTPException` on reset | Auth & RBAC enforced; supervisor sees Back to Dashboard only; SMTP error shows friendly alert without `500` | Passed cleanly | **PASS** | High | `accounts/tests.py` |
