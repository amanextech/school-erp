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

---

# Addendum — STU-IMPL-002: parents, guardians and emergency contacts (STU-003, STU-027)

**Status:** implemented and verified on disposable infrastructure; not activated; not accepted. Migrations `0997 → 0996 → 0995` (chain `0035 → 0999 → 0998 → 0997 → 0996 → 0995`).

## Model

| Table (revision) | Purpose |
|---|---|
| `related_person` (0996) | Reusable, tenant-owned contact record: name, optional mobile, email, alternate number, address; ACTIVE/INACTIVE. **Never an account.** Never matched or merged by name, number or email. `origin_school_id` records the creating school. |
| `student_guardian_relationship` (0996) | Student ↔ person, `relationship_type`, `started_on`/`ended_on`, lifecycle ACTIVE/ENDED, `is_primary`, verification (UNVERIFIED/VERIFIED/REJECTED, actor, time, optional evidence document of the **same student**). |
| `student_emergency_contact` (0995) | Student ↔ person, free-text relationship label, positive `priority`, optional `is_authorized_pickup`, dates, lifecycle. Independent of guardianship. |

Database guarantees: composite `(organization_id, …)` foreign keys (no cross-trust links); one live relationship per person, student and type; **one live primary per student** (computed `primary_marker` unique key); unique live emergency priority per student; one live emergency entry per person and student; end-date/status/verification-trail checks. No account may DELETE (grant fragment).

## Visibility and shared-person rule

* A person is visible to a school if it created the person or the person is related to a student the school has a record of. Otherwise a uniform 404 (no enumeration, no id probing). Search is by name only and returns names only; contact details appear only in person detail and relationship responses for holders of `student_relationship.view`.
* **Shared records:** if a person is related to a student that *another* school also has a record of, a school-scoped holder of `student_relationship.manage` may not change the person's contact details (403); an organization-wide holder may. Student-specific state (relationship, primary, priority, verification, dates) is per student and never shared.
* Relationships and emergency contacts follow the student's own school visibility; writes need a live school record.

## Dates and history

* `ended_on` is the last day inclusive. Without `as_of` the default view is live (ACTIVE) and started rows; with `as_of` the dates decide (`started_on <= as_of <= ended_on`). `include_history=true` adds ended rows.
* Ending requires `started_on <= ended_on <= today` (a not-yet-started row may be ended on its start date). Ended rows are final (409 on edit, verify or re-end). There is no delete route.
* Re-establishing is a new row and may not overlap an earlier period of the same person, student and type. Changing the relationship type withdraws an earlier verification.
* Primary moves, verification decisions and every mutation are audit events (field names only, never contact values); `primary_designated` and `primary_cleared` record the traceable history of the primary contact.

## Permissions (not support-grantable; seeded to TENANT_SUPER_ADMIN only)

`student_relationship.view`, `student_relationship.manage`, `student_relationship.verify`.

## Endpoints (school-scoped prefix as above)

`POST|GET /related-persons`, `GET|PATCH /related-persons/{id}`; `GET|POST /students/{id}/guardians`, `PATCH …/{rel}`, `POST …/{rel}/verify|primary|end`; `GET|POST /students/{id}/emergency-contacts`, `PATCH …/{contact}`, `POST …/{contact}/end`.

## Shared-file changes (for Acer integration)

`authz/permissions.py` (+3, inside the student block), `audit/events.py` (+3 subjects), `migrations/env.py` (+1 import), `api/students.py` (router extended; new `api/student_relationship_schemas.py`), `infrastructure/grants/student.ps1` (+3 tables), and tests: `conftest.py`, `test_db_migrations.py`, `test_db_privileges.py`, `test_org_boundaries.py`, `test_sch015_authorization_boundaries.py`, the two catalogue-size unit tests (now 56) and `test_student_migrations.py`. The permission total seeded by Acer plus 13 must equal `len(ALL)` at integration.

## Open points

* Automatic reuse of valid relationships at readmission or enrolment is **not** implemented (no readmission workflow in scope); the rows are keyed to the canonical student and person, so they can be reused later.
* Multiple primary contacts per student are not supported (initial model).
