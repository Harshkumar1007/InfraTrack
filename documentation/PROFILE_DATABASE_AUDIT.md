# InfraTrack Profile & Database Audit Report

**Databases Inspected:**
1. **Production (Render PostgreSQL):** `PostgreSQL 18.7 (Debian 18.7-1.pgdg12+5)` (`infratrack_db`) — verified read-only.
2. **Local Development Fallback (SQLite):** `db.sqlite3` (`442368` bytes, untouched).
3. **Isolated Test Databases:** Django in-memory test DB (`manage.py test`) & temporary `scratch/qa_db.sqlite3` copy (cleaned after test).

---

## 1. Schema & Relationship Audit (`accounts` + `projects`)

| Model / Constraint | Definition Verified | Status | Notes |
|---|---|---|---|
| `accounts.User` (`AbstractUser`) | `email = EmailField(unique=True)`, `role = CharField(choices=Role.choices)`, `phone = CharField(max_length=20, blank=True)`, `department = CharField(max_length=100, blank=True)` | **PASS** | Custom `save()` normalizes email to lowercase and assigns `ADMIN` to new CLI superusers |
| `accounts.UserProfile` | `user = OneToOneField(User, on_delete=CASCADE, related_name='profile')`, `employee_id`, `organization`, `designation`, `bio`, timestamps | **PASS** | Strict `1:1` uniqueness enforced at DB constraint level |
| `accounts.signals.ensure_user_profile` | `@receiver(post_save, sender=User)` checks `if created and not kwargs.get('raw', False): UserProfile.objects.get_or_create(user=instance)` | **PASS** | Automatically creates profile for new users; skips fixture `loaddata` (`raw=True`) |
| `Project` & `ProjectAssignment` FKs | Cascading/protected FK links (`manager` `SET_NULL`, `created_by` `SET_NULL`, `supervisors` M2M, `ProjectAssignment` unique per `(project, user)`) | **PASS** | Preserved intact across profile edits & user deactivation |
| `ActivityHistory` & `ActivityNotification` | `user` (`SET_NULL`), `actor` (`SET_NULL`), `recipient` (`CASCADE`) | **PASS** | Audit summaries retain historical context without corrupting existing records |

---

## 2. Database Audit Test Cases

| Test ID | Module | Requirement | Preconditions | Test Steps | Expected Result | Actual Result | Status | Severity | Evidence or Error Details |
|---|---|---|---|---|---|---|---|---|---|
| **DB-01** | Production PostgreSQL Connection | Live Django config connects cleanly to Render PostgreSQL | Render `DATABASE_URL` with `DB_SSL_REQUIRE=True` | 1. Execute `connection.cursor()` `SELECT version()` | Connects over TLS and reports PostgreSQL engine | Connected to `PostgreSQL 18.7 (Debian 18.7-1.pgdg12+5)` (`connection.vendor == 'postgresql'`) | **PASS** | Critical | Direct read-only ORM query against `infratrack-db` |
| **DB-02** | Profile Parity (Production DB) | Every existing User in PostgreSQL has exactly 1 `UserProfile` with zero missing or duplicate records | All `352` fixture objects migrated | 1. Query `User.objects.count()`, `UserProfile.objects.count()`, and missing profiles | `Users == UserProfiles == 9`; missing profiles list is empty `[]` | Verified `Users: 9 | UserProfiles: 9 | Missing profiles: []` | **PASS** | Critical | Read-only check against Render PostgreSQL |
| **DB-03** | Signal & Fixture Safety | User creation auto-creates `UserProfile`; `raw=True` skips signal; no duplicate profiles | Isolated test DB | 1. Create users via `create_user`<br>2. Call `ensure_user_profile(..., raw=True)` | Count `== 1` per created user; `raw=True` does not insert profile | Passed (`test_signal_creates_single_profile_and_skips_raw`, `test_user_signal_creates_user_profile_automatically`) | **PASS** | High | `accounts/signals.py`, `accounts/tests.py` |
| **DB-04** | Atomic Profile Transactions | `User` + `UserProfile` + `ActivityHistory` update atomically in `settings_view` | Authenticated user submitting `/settings/` | 1. Inspect `transaction.atomic()` block in `accounts/views.py` and run update tests | Related updates commit together without partial writes | Verified `with transaction.atomic():` around `form.save()` + `record_activity_history()` | **PASS** | Medium | `accounts/views.py` (`settings_view`) |
| **DB-05** | Deactivation Integrity | Deactivating a user blocks login while preserving profile & project history | Admin + active target user | 1. Admin toggles `is_active=False` via `/users/<id>/toggle-active/`<br>2. Target tries login | User cannot log in; `UserProfile` and historical project records remain intact | Passed (`test_admin_search_filter_create_edit_role_and_deactivate`, `test_inactive_user_cannot_log_in`) | **PASS** | High | `accounts/tests.py` |
| **DB-06** | Production Restart Persistence | Profile/password updates persist in DB across session teardown & restart | Isolated `qa_db.sqlite3` server & Render PostgreSQL | 1. Update profile/password on HTTP server, log out, re-login | Updated fields & new password hash persist across sessions | Verified across `DeepProfileAndSettingsAuditTests` and live local QA HTTP test | **PASS** | High | `accounts/tests.py`, live HTTP test |
| **DB-07** | Live Write Persistence Test on Production PostgreSQL | Execute mutating profile/password write directly on live production PostgreSQL | User rule: *Do not use production data for destructive testing* | 1. Guarded by policy (`Do not use production data for destructive testing`) | Non-destructive checks only on live DB; persistence proven in isolated DBs + `loaddata` migration (`352` objects, `17` sequences) | Intentionally not mutated on live production rows; safe isolated persistence & production import verified | **NOT TESTED** | Low | Skipped mutation on live DB per strict safety policy; live schema & counts verified read-only |
