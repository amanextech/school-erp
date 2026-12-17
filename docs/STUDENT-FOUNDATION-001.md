# Student Foundation — STU-IMPL-001 (STU-001, STU-002, STU-024)

**Status:** implemented and verified on disposable infrastructure; **not activated** on any persistent database; **not accepted** (Product Owner and Technical Architect acceptance pending).
**Workstream:** ASUS (database and backend). Branch `feature/student-foundation`, baseline `714d60f`. Migrations `0999 → 0998 → 0997`, descending from the activated baseline `0035`.
**Scope boundary:** guardians, emergency contacts (STU-003, STU-027), religion, social category, government identifiers and mandatory MFA are deliberately **not** part of this batch. No `web/` or OpenAPI snapshot change.

## 1. Ownership and visibility model

* A **student** is tenant-owned (`organization_id`) and is never a login or a `user_account`.
* A school sees a student only through `student_school_record` (the live relationship, one live row per student and school). Read access needs any record (so an ended school keeps its history); writes need an `ACTIVE` record.
* Every route is school-scoped. A student that does not exist, belongs to another tenant, or has no record at the school is a uniform **404**.
* Composite foreign keys `(organization_id, …)` make cross-tenant links impossible at the database level.
* Readmission to the same school adds a `READMISSION` record on the **same** canonical identity (service function; no endpoint yet).

## 2. Tables

| Revision | Tables | Permissions seeded (TENANT_SUPER_ADMIN only) |
|---|---|---|
| `0999` | `student`, `student_school_record`, `student_identity_version` (append-only, live-marker), `student_personal_detail`, `student_sensitive_detail` | `student.view`, `student.manage`, `student_sensitive.view`, `student_sensitive.manage`, `student_identity.correct` |
| `0998` | `student_document`, `student_document_version` | `student_document.view`, `.manage`, `.download`, `.verify` |
| `0997` | `student_duplicate_case` | `student_duplicate.review` |

* Date of birth is **optional**. Sensitive attributes are limited to blood group and a special-needs note, held in a separate table behind their own permissions; every read is audited.
* Identity history is preserved: a correction supersedes the live version and appends the next one with a mandatory reason; the application account can only set `superseded_at`.
* Downgrades refuse to drop populated tables and remove only their own permission rows.

## 3. Duplicate review (non-destructive)

* Screening runs inside one school's visible students only (no cross-school matching). Thresholds: 0.85 with matching date of birth, 0.95 on name alone.
* `POST /students` returns **409** when a candidate exists; the caller must resend with `duplicate_acknowledgement_reason` and hold `student_duplicate.review`, which records a `NOT_DUPLICATE` case.
* Case outcomes are `NOT_DUPLICATE`, `CONFIRMED_DUPLICATE`, `WITHDRAWN`. **No merge, no superseded status or pointer, no foreign-key repointing.** `CONFIRMED_DUPLICATE` is only a recorded decision. Any consolidation behaviour is an **unapproved policy** and a dependency for later STU work.
* Candidate names are masked unless the caller also holds `student.view`.

## 4. Endpoints (prefix `/api/v1/organizations/{organization_id}/schools/{school_id}`)

`POST|GET /students`, `GET /students/{id}`, `POST /student-duplicate-checks`, `PATCH /students/{id}/personal-details`, `GET|PATCH /students/{id}/sensitive-details`, `GET /students/{id}/identity-versions`, `POST /students/{id}/identity-corrections`, `POST /students/{id}/duplicate-scan`, `GET /student-duplicate-cases`, `POST /student-duplicate-cases/{id}/decision`, and documents: `POST|GET /students/{id}/documents`, `GET …/{doc}`, `POST …/{doc}/versions`, `GET …/{doc}/download`, `POST …/{doc}/verify`, `POST …/{doc}/retire`.

Documents reuse the shared storage, malware scanner, and upload validation (`app/documents/storage.py`); download needs the separate `student_document.download` permission and is audited. Audit records name fields only, never values.

## 5. Shared-file changes (for Acer integration)

Each is a delimited block.

| File | Change |
|---|---|
| `backend/app/authz/permissions.py` | block of 10 permissions (not support-grantable) |
| `backend/app/audit/events.py` | 8 tables added to `TENANT_SUBJECTS`; new optional `school_id` kwarg on `tenant_event` |
| `backend/migrations/env.py` | one student models import |
| `backend/app/main.py` | one import and one `include_router` |
| `backend/app/api/body_limit.py` | two upload-route entries |
| `infrastructure/grants/student.ps1` | new grant fragment (app account only; no DELETE) |
| `backend/tests/conftest.py` | student tables in `ORGANIZATION_TABLES` |
| `backend/tests/test_db_migrations.py`, `test_db_privileges.py`, `test_org_boundaries.py` | student table set, privilege expectations, route inventory and router in the authentication sweep |
| `backend/tests/test_migration_graph.py` | `_graph` fixture now copies only the baseline (`09xx` real revisions excluded) so synthetic ids do not collide |

Expected Acer conflicts are textual (set literals, lists, `include_router`). At integration the permission count seeded by Acer's migrations plus ten must equal `len(ALL)`.

## 6. Verification

See the STU-IMPL-001 completion report. All runs were on disposable MariaDB; the persistent `school_erp_dev` stays at `0035`.
