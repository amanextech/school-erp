# Student Foundation — STU-IMPL-001 (STU-001, STU-002, STU-024)

> `LAPTOP-SWITCH-001` (20 December 2026): the separate Student workstream has ended; further Student work is on `main`. The workstream and branch notes below are history.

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

---

# Addendum — STU-IMPL-003: institutional numbering and the General Register (STU-004, STU-005, STU-018, STU-019)

**Status:** implemented and verified on disposable infrastructure; not activated; not accepted. Migration `0994` (chain `0035 → 0999 → 0998 → 0997 → 0996 → 0995 → 0994`). Persistent `school_erp_dev` stays at `0995` (activated under MIG-STU-001); `0994` is a candidate.

## What is reused, what is new

* **Reused (SCH-031):** formats, prefixes, padding, reset rules, effective dates, versions, the row-locked counter, idempotent allocation and the per-school duplicate check all stay in `app/numbering`. Schemes are configured with the existing `numbering-schemes` routes (`numbering.manage`) using reference types `ADMISSION_NO` and `GR_NO`. Each reference type has its **own counter**, so the two registries never share a sequence.
* **New (student side only):** who holds an issued number, how a number is corrected, the register entry of each school record, and the readmission decision gate. No counter, format engine or sequence logic was added.

## Model (`0994`)

| Table | Purpose |
|---|---|
| `student_identifier` | One issued number (`registry_type` ADMISSION_NO or GR_NO) at one school, for one student and school record. Source `ALLOCATED` (links the SCH-031 allocation), `MANUAL` (exception, reason required) or `CORRECTION` (reason and `replaces_identifier_id` required). Status `CURRENT` or `SUPERSEDED`. A value is unique per school and registry **forever** (never reused, even after a correction); one current number per record and registry. |
| `general_register_entry` | One entry per school record (a readmission is a new record and so a new entry). Links admission and GR identifiers, `registered_on`, status `ACTIVE` / `WITHDRAWN` / `TRANSFERRED` with `exit_on` and an opaque `exit_reference` for the later workflow, `previous_entry_id` (readmission reference), the rule applied (`REUSE_PREVIOUS`, `ALLOCATE_NEW`, `NOT_APPLICABLE`) and its basis (`POLICY`, `DECISION`, `NOT_APPLICABLE`), and `finalized_at`. |
| `school_register_policy` | The school's approved GR rule for returning students (`REUSE_PREVIOUS`, `ALLOCATE_NEW`, `CASE_BY_CASE`) with a mandatory `basis_reference`. At most one active; a change retires the earlier one. Absent means **undefined**: nothing is assumed. |
| `register_readmission_decision` | An authorized decision (`REUSE_PREVIOUS` / `ALLOCATE_NEW`) for one earlier entry, with reason, basis and actor. One live decision per entry; replaceable until used, then bound to the new entry. |

Revision `0994` also adds `uq_student_record_scope (organization_id, id, school_id, student_id)` on `student_school_record`, so identifiers and entries prove at the database that they name the record's own school and student. Composite `(organization_id, …)` foreign keys block cross-trust links. Downgrade refuses while any of the four tables holds a row, and while custom roles hold the new permissions.

## Behaviour

* **Allocation** (`POST …/students/{id}/identifiers/allocate`): needs a live school record, picks the school's active scheme for the registry on the effective date, asks SCH-031 for the next number (idempotency key derived from record and registry) and records the holder. Asking again returns the same number (`200`, `allocated_now=false`). Nothing is issued when a student is created. A GR number needs the register entry first. With no active scheme the answer is `NUMBERING_SCHEME_REQUIRED`.
* **Concurrency:** the student row is locked (same student twice gives one number), the engine locks the counter (different students get distinct, gap-free numbers). The very first number of a counter may be answered `409` "the data was busy; try again" (engine-level lock race on counter creation): retrying the request is safe.
* **Manual exception and correction** need `student_identifier.correct` and a reason. A correction ends the old row (`superseded_on`) and adds the next; register entries follow the current number; history answers `as_of` any date. A finalized entry no longer changes, and neither do its numbers (`REGISTER_FINALIZED`).
* **Readmission gate:** a returning student keeps the same `student_id`. When the earlier entry holds a GR number, establishing the new entry needs either an active fixed school rule or an unused authorized decision; otherwise `409 REGISTER_DECISION_REQUIRED` (nothing is created). `REUSE_PREVIOUS` links the earlier GR identifier; `ALLOCATE_NEW` leaves the GR to be issued by the allocation route. A fixed rule cannot be overridden by a case decision. With no earlier GR number the entry is `NOT_APPLICABLE`.
* Exit references (`…/register/{id}/exit`) and `finalize` record that a later workflow ended or closed the entry; they decide nothing. The withdrawal, transfer and readmission workflows themselves are not implemented here.

## Permissions (not support-grantable; seeded to TENANT_SUPER_ADMIN only)

`student_identifier.view`, `student_identifier.allocate`, `student_identifier.correct` (also needed for manual exceptions), `student_register.manage` (entries, exit references, finalize), `student_register.decide` (school rule and case decisions). Catalogue: 61.

## Endpoints (school-scoped prefix as above)

`GET /student-registries`; `GET|PUT /student-register-policy`; `GET /students/{id}/identifiers` (`include_history`, `as_of`); `POST …/identifiers/allocate`; `POST …/identifiers/manual`; `POST …/identifiers/{student_identifier_id}/correct`; `GET|POST /students/{id}/register` (`as_of`); `POST …/register/{register_entry_id}/exit|finalize`; `GET /students/{id}/register-readmission`; `GET|POST /students/{id}/register-decisions`. Responses carry numbers and dates only; no name, birth date or contact detail.

## Unresolved regulatory configuration

No board-, state- or trust-specific GR rule is built in. Until a school records its rule (or an authorized case decision), every returning student whose earlier entry holds a GR number is held at `REGISTER_DECISION_REQUIRED`. The Product Owner or school must supply the governing rule and its citation (the `basis_reference`) per school. How admission numbers behave at readmission is likewise unspecified here: a new record may be issued a new admission number through the ordinary allocation route.

## Shared-file changes (for Acer integration)

`authz/permissions.py` (+5 in the student block), `audit/events.py` (+4 subjects), `migrations/env.py` (+1 import), `api/students.py` (+13 routes; new `api/student_register_schemas.py`), `students/models.py` (one unique constraint), `errors.py` (+`CodedConflict`) and `main.py` (+1 handler): a `CodedConflict` returns its stable `reason` as the error `code` (for example `REGISTER_DECISION_REQUIRED`, `REGISTER_FINALIZED`, `IDENTIFIER_VALUE_TAKEN`, `NUMBERING_SCHEME_REQUIRED`, `REGISTER_ENTRY_REQUIRED`) so the frontend can act on it; all other conflicts still return `CONFLICT`. `infrastructure/grants/student.ps1` (+4 tables). The OpenAPI snapshot under `web/` was **not** touched; Acer must regenerate it.

## Open points

* A manual number equal to what a scheme would later issue makes the allocation fail closed (`IDENTIFIER_VALUE_TAKEN`) rather than skip; resolution is a new scheme version (the engine's existing rule).
* `allocation_id` is a single-column foreign key (SCH-031 has no `(organization_id, id)` key); its tenancy is enforced by the service, while student, school and record tenancy are enforced by the database.

## Verification (STU-IMPL-003, disposable MariaDB only)

* New module `tests/test_student_register.py`: 14 tests (per-school and per-registry independence, idempotent allocation, real parallel allocation, configuration change not rewriting issued numbers, corrections and history, manual exception, authorization and tenancy, database guards, exit and finalize, readmission decision and school rule, audit, no identifier on profile schemas).
* One focused run of 1,184 tests passed (0 failed): the new module, `test_students_foundation`, `test_student_relationships`, `test_db_migrations`, `test_db_privileges`, `test_org_boundaries`, `test_sch015_authorization_boundaries`, `test_school_foundation_007`, `_r1`, `_r2`. A separate run of `test_student_migrations`, the two catalogue unit tests, `test_migration_graph` and `test_audit_records`: 57 passed. `alembic check` was clean at `0994`. No full regression was run.
* Read-only schema preflight against persistent `school_erp_dev`: actual revision `0995`; status BEHIND (this checkout's head is the unactivated candidate `0994`), as expected. Nothing was migrated or written.

## STU-IMPL-003-R1 — acceptance evidence reconciliation

Existing tests were inspected first; only gaps were closed with two focused tests (no application defect was found, no application code changed).

| Criterion | Evidence |
|---|---|
| AC-10 unauthorized school | `test_authorization_and_tenancy` (every route refused for unauthorized people, other school 404, other trust refused); new `test_r1_refusals_…`: another school gets the **identical** 404 body for a real and an unknown student on five read and write routes, discloses neither name nor number, and issues nothing. |
| AC-18 decision recording | `test_returning_student_needs_a_decision…`, `test_school_rule_applies…`; new test reads the stored rows: decision, reason, basis reference, deciding user and status for a case decision, and rule, basis and deciding user for the school policy; supersession keeps history. |
| AC-19 duplicates | Service: `IDENTIFIER_VALUE_TAKEN` for manual and corrected numbers, including a value superseded by a correction (never reused). Database: unique (organization, school, registry, value) refuses a direct insert. |
| AC-20 idempotent allocation | `test_repeated_allocation_is_idempotent_and_linked`, `test_concurrent_allocations_never_duplicate`; new test: repeats leave `numbering_allocation` unchanged and a second holder row for one allocation is refused. |
| `uq_student_record_scope` | Key is `(organization_id, id, school_id, student_id)`, a superset of the primary key, so it cannot reject any existing row. New migration test: at `0995` a student with an ended record and a readmission record is carried through upgrade, downgrade and re-upgrade with both rows intact. The register readmission tests use the same shape. |

Recoverable concurrency (`409` "busy, try again" on the first number of a counter) is retried by the test and documented; it is not counted as a duplicate-allocation defect (no duplicate or gap was ever observed).

---

# Addendum — STU-IMPL-004: academic enrollment and year history (STU-006)

**Status:** implemented and verified on disposable infrastructure; not activated; not accepted. Candidate migration `0993` (chain `… → 0995 → 0994 → 0993`). Persistent `school_erp_dev` stays at `0994`.

## What is reused, what is new

* **Reused (School Foundation):** `academic_year`, `school_academic_config`, `academic_class`, `academic_stream`, `academic_section`, `campus`, `school_campus_assignment` and `academic_campus_association` are read, never copied. A student's school record, the Student scope helpers (`begin`, `visible_student`), the audit service and the grant fragment are the existing ones.
* **New (student side only):** `student_enrollment` (one student, one school record, one academic year) and `student_enrollment_placement` (dated class, stream, section and campus within the enrollment). No class, stream or section master was added.

## Model (`0993`)

| Table | Purpose |
|---|---|
| `student_enrollment` | `student_id`, `student_school_record_id`, `school_id`, `academic_year_id` and the year's `config_id`, `status` ACTIVE or ENDED, `started_on`, `ended_on` (last day, inclusive), `end_reason`, optional `enrollment_reference` (a label chosen by the school, never generated) and `remarks`. |
| `student_enrollment_placement` | One row per placement: `class_id`, optional `stream_id`, `section_id`, `campus_id`, `effective_from`, `effective_to`, status CURRENT or HISTORICAL, `reason`, `placed_by_user_id`. |

Database guarantees: composite `(organization_id, …)` keys keep every row inside one trust; the enrollment's record, school and student must agree (`uq_student_record_scope`); the enrollment's year must belong to the school **and** carry the configuration the enrollment records (`uq_academic_year_scope_config`, added to `academic_year`); a placement's class, stream and section must belong to that configuration and the section to the class named (`uq_academic_section_scope_class`, added to `academic_section`); one ACTIVE enrollment per school record (`live_marker`); one CURRENT placement per enrollment (`current_marker`); a reference is used once per school and year; an ended enrollment has a date and reason; dates never run backwards; a CURRENT placement is open and a HISTORICAL one closed. The two added keys are additive on School Foundation tables (no column or row changes). Downgrade refuses while either new table holds a row, and while custom roles hold the new permissions.

## Behaviour

* **Enrol** (`POST …/students/{id}/enrollments`): needs a live school record and `student_enrollment.manage`; the year must exist at this school (an unknown year and another school's year give the same `404`), be DRAFT or ACTIVE (`YEAR_NOT_OPEN`) and have a configuration (`YEAR_NOT_CONFIGURED`). `started_on` lies in the year and not before the record. A second active enrollment is `ENROLLMENT_EXISTS` (also the answer to a retry or a parallel twin); an enrollment may not overlap an earlier one (`ENROLLMENT_OVERLAP`). A placement may be sent with it (needs `student_placement.manage` too). Nothing is promoted, numbered or transferred.
* **Place and change** (`POST …/enrollments/{id}/placements`): the first placement starts with the enrollment; a change must carry `expected_placement_version` and a reason, start after the current placement began and inside the year and enrollment, closes the current row the day before and adds the next. Any structure that is not an active part of the year's configuration gives one `422` whatever the cause. A section fixes its stream; a stream needs a class that allows streams; a campus must be assigned to the school on the date and, where the school configured campuses for the section, stream or class, be one of them.
* **End** (`POST …/enrollments/{id}/end`): reason required; the date lies between the enrollment (and its current placement) and the earlier of the year's end and the record's end; the current placement closes with it. An ended enrollment cannot be edited, placed or ended again. The school record cannot end while an enrollment is ACTIVE (`ENROLLMENT_ACTIVE`, `students/service.py`).
* **Read**: current (`…/enrollments/current`), one enrollment, the list (live by default; `include_history=true` needs `student_enrollment.history`), the placement history (needs history), and the students of a year (`…/academic-years/{year_id}/student-enrollments`, filters `class_id`, `stream_id`, `section_id`, `status`, `limit` ≤ 200, `offset`; ended or all need history). Responses carry identifiers only: no name, birth date or contact detail.
* **Concurrency**: the student and enrollment rows are locked in a fixed order; database keys decide the last tie. Parallel enrolments give one `201`; parallel moves from one version give one `201`.

## Permissions (not support-grantable; seeded to TENANT_SUPER_ADMIN only)

`student_enrollment.view`, `student_enrollment.manage`, `student_enrollment.history`, `student_placement.manage`. Catalogue: 65.

## Shared-file changes (for Acer integration)

`authz/permissions.py` (+4 in the student block), `audit/events.py` (+2 subjects), `migrations/env.py` (+1 import), `api/students.py` (+8 routes; new `api/student_enrollment_schemas.py`), `students/service.py` (the `ENROLLMENT_ACTIVE` guard), `academics/models.py` (the two additive unique keys), `infrastructure/grants/student.ps1` (+2 tables, column-scoped updates, no DELETE). `CodedConflict` codes: `ENROLLMENT_EXISTS`, `ENROLLMENT_OVERLAP`, `ENROLLMENT_ENDED`, `ENROLLMENT_ACTIVE`, `ENROLLMENT_REFERENCE_TAKEN`, `YEAR_NOT_OPEN`, `YEAR_NOT_CONFIGURED`, `PLACEMENT_DATE_CONFLICT`. The OpenAPI snapshot under `web/` was **not** touched; Acer must regenerate it.

## Open points

* The rule "one ACTIVE enrollment per school record" is the chosen conflict rule (no other was supplied); pre-enrolling a student in a *future* year while the current one is active needs a product decision (promotion, STU-010 and later).
* Class, section and stream `effective_to` are treated as inclusive here; the campus association and assignment rules keep their own exclusive end.
* A section's stream and a class's `allows_streams` are checked by the service (the database proves ownership, class membership and configuration only).
* Capacity is not enforced (SCH-026 and later activities).


# Addendum — STU-IMPL-005: planned lifecycle, search, subjects, eligibility, capacity and rosters

**Activities:** STU-006-R1 (planned enrollment lifecycle), STU-007 (search and authorized edits), STU-022 (subject enrollment), STU-023 (eligibility and capacity validation), STU-025 (roster integrity), STU-028 (academic eligibility and regulatory validation).
**Status:** implemented and verified on disposable infrastructure; **not activated, not accepted**. `0993` (unactivated, corrected in place) and new candidate `0992` (chain `… → 0994 → 0993 → 0992`). Persistent `school_erp_dev` stays at `0994`; `school_erp_test` is untouched.

## Lifecycle definition (FR-01)

`student_enrollment.status` is **PLANNED / ACTIVE / ENDED / CANCELLED**.

* **ACTIVE is a lifecycle state** (activated and not yet ended), not a date test. An enrollment is **effective on a date** only if its status is ACTIVE or ENDED and `started_on ≤ date ≤ ended_on` (open end for ACTIVE). PLANNED and CANCELLED are never effective. Rosters, capacity occupancy and "current enrollment" use exactly this rule.
* **Database guarantees:** at most one ACTIVE enrollment per school record (`live_marker`); at most one PLANNED-or-ACTIVE enrollment per record and year (`open_marker`, `uq_enrollment_open_year`). A cancelled or ended row frees the year.
* **Planning never touches the present.** A plan closes nothing, moves nothing and never activates itself. A planned placement withdraws (status WITHDRAWN) rather than rewrites when corrected; an ACTIVE placement change closes the old row as HISTORICAL.
* **Activation** (`POST …/enrollments/{id}/activate`, `student_enrollment.manage`) is explicit. Under the year seat lock it re-runs eligibility (purpose ACTIVATE) and requires an ACTIVE year, a placement, no other ACTIVE enrollment and the subject-group minimums. The planned placement and subjects start on the activation date. The evaluation is stored in `eligibility_snapshot_json` with `activated_by_user_id`/`activated_at`.
* **Direct ACTIVE creation** runs eligibility purpose ENROLL (school rules, conflicts, placement validity and, when placed, capacity); it does not require subjects.
* **Cancel** (`…/cancel`) applies to PLANNED only and keeps the row, reason and history. An ACTIVE enrollment is ended, never cancelled. Ending the school record is refused while a PLANNED or ACTIVE enrollment exists.
* **Placement versions grow monotonically along an enrollment** (a replacement row's `row_version` continues from the one it replaces). Found by the parallel-move test: a fresh row restarting at version 1 let a stale client pass the optimistic check. This fixes a latent defect in the STU-IMPL-004 behaviour.

## Corrections to candidate `0993`

New columns `activated_by_user_id`, `activated_at`, `eligibility_snapshot_json` (JSON-checked) and computed `open_marker`; status check now includes PLANNED and CANCELLED; `end_reason` is required exactly for ENDED/CANCELLED; `activated_at` is present exactly for ACTIVE/ENDED. Placement: `reserves_capacity`, WITHDRAWN status and computed `start_marker` (a withdrawn row no longer holds its start date). `0993` was never activated.

## New candidate `0992`

Tables `student_eligibility_rule`, `student_subject_enrollment`, `student_eligibility_exception` (all composite `(organization_id, …)` keys; no DELETE for the application account; column-scoped UPDATE) and `uq_curr_offering_scope_subject` on `curriculum_offering` so an offering's subject cannot be forged. Eight permissions, seeded to TENANT_SUPER_ADMIN only, none support-grantable: `student_academic.search`, `student_subject.view`, `student_subject.manage`, `student_eligibility.evaluate`, `student_eligibility.manage`, `student_eligibility.exception`, `student_capacity.view`, `student_roster.view`. Catalogue 65 → **73**; student permissions 22 → **30**. Downgrade refuses while any of its tables holds rows or custom roles hold its permissions.

## Search and authorized edits (STU-007)

`GET …/students/search` extends the list with filters (name or number text, student id, admission and GR number, year, enrollment status, class, section, stream, campus, record status), deterministic sort (name, admission_no, gr_no, student_id) and pagination (limit ≤ 200). Authorization is layered: academic filters need `student_academic.search`; admission/GR search, sort and display need `student_identifier.view`; ENDED, CANCELLED or ALL enrollment statuses need `student_enrollment.history`; names need `student.view`. A refused filter is a 403 that discloses nothing, and the same query without the right never shows what the filter would reveal. **No generic edit endpoint was added**: authorized edits continue to use the dedicated Student Foundation services (identity, personal, guardians, identifiers, enrollment, placement), each with its own permission, version check and audit.

## Subject enrollment (STU-022)

`student_subject_enrollment` records one subject per enrollment through a **school-configured curriculum offering** (scope must match the placement's level/class/stream/section). Assigned only to a PLANNED or ACTIVE enrollment with a current placement; the subject must be active and not already live (database-unique). A subject-group `max_select` is enforced on assignment, `min_select` on activation. A change ends the old row the day before and adds a new one with `replaces_id`; ending an enrollment ends its subjects. Endpoints: list, available (with group states), assign, change, end.

## Capacity (STU-023)

Reuses the School Foundation `academic_capacity_plan`; no second capacity model.

* Only **APPROVED/RETIRED** plans, valid on the date, are enforced. DRAFT plans and the structural `academic_section.capacity` are **advisory** (reported, never blocking).
* Seats are counted under the academic-year row lock with locking reads, so the last seat goes to exactly one request. Occupancy = ACTIVE enrollments effective on the date with a CURRENT placement in scope, plus PLANNED placements that **reserve**.
* **Reservation policy:** a plan reserves a seat only if the request sets `reserve_capacity=true` *and* an approved plan applies (otherwise 409 `CAPACITY_NOT_CONFIGURED`). A plain plan holds none. Cancel or withdraw releases the seat at once. This is the configuration-authorized reservation the assignment asks for; making it automatic is a Product Owner decision.
* Capacity is never waivable by exception. `GET …/academic-years/{id}/student-capacity` reports approved, occupied, reserved and available per scope.
* **Open gap (SCH-026 P-3):** whether Admissions must also enforce approved capacity is still an open Product Owner decision; nothing here assumes it.

## Eligibility and regulatory validation (STU-023, STU-028)

Every check returns a structured outcome **PASS / FAILED / NOT_CONFIGURED / WAIVED** with source, reason code and rule reference; the disposition is PASS or BLOCKED. **NOT_CONFIGURED never blocks and is never reported as satisfied**: it appears in `unverified`. Built-in structural checks (school record active, year state and configuration, conflicting enrollment, placement validity and presence, capacity, subject requirements and applicability) are never waivable. School-configured rules (`MIN_AGE`, `MAX_AGE`, `PRIOR_CLASS_COMPLETED`, `DOCUMENT_VERIFIED`; effective-dated, retired not deleted; age measured on the year's first day) are authored by the school through `student_eligibility.manage`. `ADMISSION_PREREQUISITES` is always NOT_CONFIGURED (Admissions is not modelled); `SCHOOL_ELIGIBILITY_RULES` is NOT_CONFIGURED when no rule applies. **No regulatory rule, age threshold, board rule or subject-combination policy is built in.**

**Exceptions** waive one FAILED school rule on one enrollment, only when the rule `allows_exception`; they need `student_eligibility.exception`, a mandatory reason, record the original outcome, reason code, rule and actor, are revoked (never deleted) and audited without personal values. There is no generic override.

## Rosters (STU-025)

Rosters are **derived** (no roster table), so they cannot drift from enrollments and placements. `GET …/academic-years/{id}/student-roster` supports lifecycle EFFECTIVE (with `as_of`) or PLANNED, class/stream/section/campus filters and pagination. A past `as_of` needs `student_enrollment.history`; names appear only with `student.view`.

## Unresolved policy dependencies (reported, not invented)

Subject-combination restrictions; compulsion of MANDATORY offerings outside a group; admission prerequisites; any statutory/board eligibility rule; automatic (non-requested) seat reservation; Admissions-side capacity enforcement (SCH-026 P-3); automatic activation of a plan when the year opens.

## Shared-file changes (Acer integration)

`authz/permissions.py` (+8), `audit/events.py` (+3 subjects), `migrations/env.py` (+1 import), `academics/extended_models.py` (+1 unique constraint), `students/service.py` (end-record guard counts PLANNED), `main.py` (+1 router, declared before the student router so `/students/search` is not read as an id), `infrastructure/grants/student.ps1`; new `api/student_academic_ops.py`. **Acer dependency:** the OpenAPI contract must be regenerated (new routes and fields: `status` on enrollment create, `reserve_capacity`, `reserves_capacity`, `activated_at`, `started_on` on enrollment update). `web/` and `web/tests/contract/openapi.json` were not touched.


# Addendum — STU-IMPL-005-R1: acceptance reconciliation

**Status:** verified on disposable infrastructure; migrations `0993` and `0992` remain **unactivated** and unchanged by this reconciliation; persistent `school_erp_dev` at `0994`.

## Findings

1. **Eligibility semantics (confirmed, no change).** A rule that the school configures is a mandatory requirement: when it applies and fails, the outcome is FAILED and the operation blocks (`ELIGIBILITY_BLOCKED`). Missing data a configured rule needs (no date of birth, no document, no prior-class record) is FAILED, never NOT_CONFIGURED. Where no rule applies, `SCHOOL_ELIGIBILITY_RULES` is NOT_CONFIGURED: reported as unverified, never blocking, never "satisfied". The model has no separate "optional rule" concept: absence is the optional case. Exceptions waive one FAILED school rule, only if it allows exceptions, need `student_eligibility.exception`, and never reach built-in checks, tenant isolation or database integrity.
2. **Capacity lifecycle (confirmed, no change).** SCH-026 retirement end-dates an APPROVED plan to the previous school day (or clears the figure if it never took effect) and keeps the approved figure for history. `resolve_academic_capacity` and the Student `capacity._applies` use the same rule: a RETIRED plan with a figure governs only its end-dated period. Consequently a claim dated inside the period is still evaluated and counted against it, and a claim from the retirement date onward is no longer constrained by it. That follows SCH-026; it is a Product Owner matter whether retiring a plan without replacing it should leave later days unconstrained.
3. **Mandatory subject offerings (corrected).** `curriculum_offering.offering_type` defaults to MANDATORY, so it cannot show deliberate designation. The explicit School Foundation construct is a **MANDATORY_SET** subject group (its items must be MANDATORY offerings). Student Foundation now requires **every active member** of an applicable MANDATORY_SET before activation (`MANDATORY_SET_INCOMPLETE`, a built-in check that exceptions cannot waive) and does not cap such a set by `max_select`. ELECTIVE_GROUP rules (`min_select` at activation, `max_select` at assignment) are unchanged. **Not enforced, by design:** standalone MANDATORY offerings outside a set (reported as `STANDALONE_MANDATORY_OFFERING_COMPULSION_NOT_CONFIGURED`) and any subject-combination restriction (none is configured in the Foundation).
4. **Migration evidence (AC-35).** See the acceptance table. No migration file changed in this reconciliation.

## Code changes

`students/subjects.py` (`GroupState.member_count/required/mandatory_set`; no `max_select` cap for MANDATORY_SET), `students/eligibility.py` (`MANDATORY_SET_INCOMPLETE`), `api/student_enrollment_schemas.py` and `api/student_academic_ops.py` (`member_count`, `required` on group state; renamed unresolved-policy code). New focused tests `tests/test_student_academic_ops_r1.py` (3). No migration, permission, route or privilege change.

## Remaining policy dependencies

Subject-combination restrictions; compulsion of standalone MANDATORY offerings; admission prerequisites; statutory or board eligibility rules; automatic seat reservation; Admissions-side capacity enforcement (SCH-026 P-3); whether retiring a plan without a successor should leave later days unconstrained.

# Addendum — STU-IMPL-006: student lifecycle (STU-009 .. STU-013)

**Status:** implemented and verified on disposable MariaDB only. Candidate migration `0991` (revises `0992`) is **unactivated**; persistent `school_erp_dev` stays at `0992`, `school_erp_test` at `0019`. Backend and database only: `web/` and `web/tests/contract/openapi.json` were not touched.

## Scope and behaviour

| Activity | Behaviour |
|---|---|
| **STU-009 Transfer within a Trust** | `student_transfer`: REQUESTED → ACCEPTED / REJECTED → COMPLETED, or CANCELLED. The source school requests and cancels; the **destination** school decides and completes; the requester can never decide their own request (`SEPARATION_OF_DUTIES`). One open transfer per student (`live_marker` unique key; concurrent requests: one 201, the rest 409 `TRANSFER_IN_PROGRESS`). A destination in another organization is a 404 in the API and is also refused by the composite foreign keys. Completion is one transaction: close the source record, active enrollments and register entry (exit `TRANSFERRED`), open the destination record (`origin = 'TRANSFER'`) and optionally create the destination enrollment through the ordinary `create_enrollment`, so an invalid placement or exhausted capacity rolls the whole transfer back. The canonical student, source history and every previously issued number are untouched; admission and GR numbers are **not** carried across. |
| **STU-010 Bulk promotion** | `student_promotion_batch` / `student_promotion_item`. Preview stores a per-student outcome: `ELIGIBLE`, `BLOCKED` (no progression rule, structural, capacity, graduating class), `REQUIRES_REVIEW` (waivable school-rule failure, alternative pathway, rule that `requires_approval`), `ALREADY_PLANNED`, `ALREADY_PROCESSED`. Review records decision, rule, reason, actor and time; hard blocks cannot be waived. Execution creates **PLANNED** enrollments only (current enrollments are never closed), per student inside a savepoint, so one failure (for example capacity) does not affect the others; it is idempotent and safe to repeat or run concurrently (callers either complete or are told the data was busy; no duplicate enrollment). |
| **STU-011 Withdrawal** | `student_withdrawal`, immutable and unique per school record (`ALREADY_WITHDRAWN`). Leaving date must be ≤ today and ≥ the record start. Ends the active enrollment, cancels planned ones, ends the record and register entry (exit `WITHDRAWN`); blocked while a transfer is open. The response reports `clearance: "NOT_CONFIGURED"`: **no fee-clearance requirement is invented**. |
| **STU-012 Certificates** | `student_certificate_config` (per school and type `LEAVING` / `TRANSFER`: which allowed fields appear, notice text) must be **activated with an `approval_reference`** before anything can be issued (`CERTIFICATE_CONFIG_REQUIRED`). Numbers come from an active `CERTIFICATE` numbering scheme (`NUMBERING_SCHEME_REQUIRED`). One certificate per record and type; every version is an immutable snapshot with a SHA-256. Correction, reissue and void need `student_certificate.correct` and a reason and add a version; earlier versions stay retrievable. Issue requires a recorded departure (withdrawal or completed transfer). **No statutory layout is encoded.** |
| **STU-013 Readmission** | Reuses the canonical student and opens a new school record (`origin = 'READMISSION'`). `admission_number_decision` is mandatory: missing → `ADMISSION_NUMBER_DECISION_REQUIRED`; `REUSE_PREVIOUS` → `ADMISSION_REUSE_NOT_SUPPORTED` (no universal reuse rule exists); `ALLOCATE_NEW` or `DEFER` are accepted. The existing STU-019 GR gate is enforced before anything is written (`REGISTER_DECISION_REQUIRED`). A duplicate live record is `RECORD_LIVE_EXISTS`. An optional PLANNED enrollment passes eligibility and capacity, atomically with the readmission. |

`GET /students/{id}/lifecycle-history` returns withdrawals, transfers, certificates, readmissions and promotions for a visible student, authorized by `student_lifecycle.view`.

## Database (`0991`)

Eight tables: `student_transfer`, `student_promotion_batch`, `student_promotion_item`, `student_withdrawal`, `student_certificate_config`, `student_certificate`, `student_certificate_version`, `student_readmission`. Every foreign key to a school, student, record, enrollment or year includes `organization_id`. `student_school_record.origin` gains `'TRANSFER'`. Fourteen permissions are seeded to the tenant super administrator only and are **not support-grantable**: `student_transfer.{view,request,decide,complete}`, `student_promotion.{preview,review,execute}`, `student_withdrawal.manage`, `student_certificate.{view,issue,correct,configure}`, `student_readmission.manage`, `student_lifecycle.view` (catalogue 73 → 87). The application account has INSERT only on `student_withdrawal`, `student_certificate_version`, `student_readmission`, and column-limited UPDATE on the workflow tables (`infrastructure/grants/student.ps1`). **Downgrade** refuses while any new table holds a row, while a record created by a transfer exists, or while a custom role holds a new permission; the `origin` check returns to its exact `0992` name.

## Shared-file changes (Acer integration)

`students/enrollment.py` (extracted `close_active` / `cancel_planned`, behaviour unchanged), `students/service.py` (`readmit_student` now delegates to `open_record`), `students/models.py` (origin CHECK), `authz/permissions.py` (+14), `audit/events.py` (+8 subjects), `migrations/env.py`, `main.py` (+1 router), `infrastructure/grants/student.ps1`; new `api/student_lifecycle.py`, `api/student_lifecycle_schemas.py`, `students/lifecycle*.py`, `promotion.py`, `certificates.py`. Tests updated for the new tables, permission count and route inventory (`conftest.py`, `test_db_migrations.py`, `test_db_privileges.py`, `test_org_boundaries.py`, `test_student_migrations.py`, two catalogue unit tests). **Acer dependency:** regenerate `web/tests/contract/openapi.json` (23 new routes); no frontend code was changed.

## Verification (disposable MariaDB only)

`tests/test_student_lifecycle.py` (14 tests, including parallel transfer, withdrawal, certificate, readmission and promotion runs); `test_student_migrations.py` (round trip to baseline and back, populated-table and transfer-origin downgrade refusals, `alembic check`); `test_db_migrations.py`; `test_db_privileges.py`; `test_org_boundaries.py`; catalogue unit tests; and the affected existing Student suites (enrollment, academic ops and R1, register, foundation, relationships): 85 passed. No full backend regression and no authorization sweep (`test_sch015`) was run.

## Unresolved policy and regulatory dependencies (reported, not invented)

Admission-number reuse on readmission; GR reuse (existing STU-019 gate remains the only rule); statutory leaving/transfer certificate layout and approval authority (schools supply an approval reference only); fee clearance (an explicit integration requirement for the future Fees module); automatic seat reservation and subject-combination rules on promotion and transfer; whether a destination school may refuse on grounds other than capacity and eligibility.


# Addendum — STU-IMPL-007: imports, history, matching, guardian privacy, consent, privacy requests, retention (STU-008, STU-014, STU-016, STU-020, STU-026)

**Status:** implemented and verified on disposable MariaDB only. Candidate migration `0990` (revises `0991`) is **unactivated**; persistent `school_erp_dev` stays at `0991`, `school_erp_test` at `0019`. Backend and database only: `web/` and `web/tests/contract/openapi.json` were not touched.

## Scope and behaviour

| Activity | Behaviour |
|---|---|
| **STU-008 Existing-student import** | `student_import_job` / `student_import_row`. Upload (CSV UTF-8 or XLSX; type decided from the bytes, 2 MiB, 2,000 rows, 40 columns, no extra dependency — a bounded stdlib XLSX reader that never evaluates formulas) parses and validates in memory and stores **row outcomes only** (`VALID`, `INVALID`, `POSSIBLE_DUPLICATE`, `NUMBER_CONFLICT`, `REQUIRES_REVIEW`) with reason codes; previewing changes no student data. Column mapping is configurable (`full_name` or `given_name`+`family_name`, `date_of_birth`, `admission_number`, `gr_number`, `joined_on`, `academic_year`, `class_name`). Text cells that start with `=`, `+`, `@` are refused. Look-alikes (same school, existing rule) and repeats inside the file are `POSSIBLE_DUPLICATE`: nothing is merged; a reviewer with `student_duplicate.review` decides `CREATE_NEW` (a recorded `NOT_DUPLICATE` case) or `SKIP`. Admission numbers already issued, repeated in the file, or allocated by a scheme are `NUMBER_CONFLICT`. Execution runs under the school lock, per row in a savepoint, re-checks numbers and look-alikes, creates an ordinary `student` + INITIAL identity version + school record (`origin = 'IMPORT'`) and a MANUAL admission identifier; it never creates a user account. A retry or parallel call returns the finished job. The same file and mapping returns the same job (idempotency key = file SHA-256 + mapping, or an explicit key). Row values are cleared when the job ends. **Not imported, by design:** General Register numbers (reported as `GR_NUMBER_NOT_ISSUED`; register entries have their own gated workflow) and academic placements (a row that carries one is `REQUIRES_REVIEW`, or `INVALID` with `ACADEMIC_CONFIG_MISSING` when the school has no academic year). |
| **STU-014 History** | `GET /students/{id}/history` (`student_history.view`): a bounded (≤ 200), filterable, chronological read model over identity versions, school records (with import provenance), enrollments, placements, subject enrollments, identifiers, transfers, promotions, withdrawals, certificates and versions, readmissions — no new history table. Identity values appear only for callers who also hold `student.view`. Corrections remain the existing append-only mechanisms (identity version with previous value, reason, actor; certificate version; superseded identifier); there is no route that rewrites history. Other schools' records are never read. |
| **STU-016 Masked matching** | `student_identity_match_case` + immutable `student_identity_match_decision`. `POST /students/{id}/identity-matches/search` (`student_match.search`) looks only inside the caller's organization, only at students with no record at this school, and returns masked name, birth year, basis and score — never the other student's id, school, numbers or guardians. Outcomes `POTENTIAL_MATCH`, `REQUIRES_REVIEW`, `CONFIRMED_MATCH`, `NOT_A_MATCH`; a decision needs a reason (`student_match.review`); a decided case can only be reopened. A confirmed match changes nothing else: no merge, disclosure, transfer, account or history change. Parallel searches open one case per pair. |
| **STU-020 Guardian and document privacy** | New permission `student_relationship.contact_view`: without it guardian and emergency-contact phone numbers, e-mail and address are masked in every response (`related_person` reads included). Existing protections confirmed by tests: school-scoped person visibility, refusal of an update to a person shared with another school unless the caller holds the permission trust-wide, separate `student_relationship.verify`, no account creation, document download/verify/retire permissions with ownership checks and no public URLs. |
| **STU-026 Consent, privacy requests, retention** | `student_processing_purpose` (school or trust-wide, with the *configured* ground — consent is one of five), `student_consent_decision` (versioned, append-only, one live row per student and purpose, representative must be a recorded guardian), `student_privacy_request` + `student_privacy_request_event` (SUBMITTED → VERIFIED → DECIDED → COMPLETED, or WITHDRAWN; verification reference, decision reason and completion evidence are required; an **erasure assessment can never end in fulfilment** — only retention, rejection or referral — and the stored assessment names the active holds and policies), `student_retention_policy` (versioned, draft → active needs an approval reference, one active version per scope and category), `student_retention_hold`. `evaluate_retention` reports `CLOCK_NOT_STARTED`, `WITHIN_PERIOD`, `EXPIRED`, `HELD` or `NO_PERIOD_SET`; **nothing is archived, anonymised or deleted** and no statutory period is built in. Withdrawal of consent deletes nothing. |

## Database (`0990`)

Ten tables: `student_import_job`, `student_import_row`, `student_identity_match_case`, `student_identity_match_decision`, `student_processing_purpose`, `student_consent_decision`, `student_privacy_request`, `student_privacy_request_event`, `student_retention_policy`, `student_retention_hold`. Every foreign key to a school, student, school record, person or purpose includes `organization_id`; an import row reaches its record through `(organization_id, record_id, school_id, student_id)`. Unique keys: import idempotency per school, one import row per row number and per created record, one match case per pair, one live consent per student and purpose (`live_marker`), one active retention version per scope and category. CHECK constraints enforce statuses and the evidence each status needs. `student_school_record.origin` gains `'IMPORT'`. Fifteen permissions are seeded to the tenant super administrator only and are **not support-grantable** (catalogue 87 → 102; student permissions 44 → 59). The application account has INSERT only on the decision/event tables, UPDATE of `superseded_at` alone on consent decisions, column-limited UPDATE on the workflow tables, and no DELETE anywhere (`infrastructure/grants/student.ps1`). **Downgrade** refuses while any new table holds a row, while an imported school record exists, or while a custom role holds a new permission.

## Shared-file changes (Acer integration)

`app/students/models.py` (origin CHECK), `app/api/students.py` (contact masking via `_reveal_contacts`), `app/authz/permissions.py` (+15), `app/audit/events.py` (+10 subjects), `migrations/env.py`, `app/main.py` (+1 router), `infrastructure/grants/student.ps1`; new `api/student_governance*.py`, `students/governance_models.py`, `import_files.py`, `importer.py`, `history.py`, `matching.py`, `privacy.py`, `retention.py`. Tests updated for the new tables, permission count and route inventory (`conftest.py`, `test_db_migrations.py`, `test_db_privileges.py`, `test_org_boundaries.py`, `test_student_migrations.py`, two catalogue unit tests) and `test_student_relationships.py` (its manager now holds the contact-view permission; behaviour change: guardian/contact details are masked without it). **Acer dependency:** regenerate `web/tests/contract/openapi.json` (35 new routes; guardian and person responses may now carry masked values, and file upload is `multipart/form-data`); no frontend code was changed.

## Verification (disposable MariaDB only)

`tests/test_student_governance.py` (15 tests: CSV and XLSX imports, file refusals, duplicate review, partial failure, parallel execution, history, masked matching, guardian masking, documents, consent, privacy requests, retention, database constraints, permissions); `test_student_migrations.py` and `test_db_migrations.py` (37 passed, including the 0990 populated-downgrade refusal and the round trip to baseline); `alembic check` clean; and the affected existing suites (relationships, foundation, lifecycle, org boundaries, privileges, catalogue unit tests: 1,233 passed). No full backend regression and no authorization sweep (`test_sch015`) was run.

## Unresolved policy and regulatory dependencies (reported, not invented)

Statutory retention periods and who may approve them; the lawful ground for each processing purpose (the institution configures it, the system does not decide it); rules for guardian representation of older students and for evidence of representation; how long import source files and row values may be kept (currently: never stored / cleared at job end); GR-number import and academic-history import (need their own gated workflows); whether a confirmed cross-school match may later feed transfer or readmission; erasure and anonymisation workflows (not built; assessments only); privacy-notice content and versioning; grievance-redressal timelines.


# Addendum — STU-IMPL-007-R2: consolidated corrections (STU-008, STU-014, STU-020, STU-026)

**Status:** implemented and verified on disposable MariaDB only; **uncommitted** in the ASUS working tree. Candidate migration `0990` was amended in place (it is unactivated; `0999–0991` are untouched); the head is still `0990`. Persistent `school_erp_dev` stays at `0991`. Backend, database and documentation only.

| Correction | Behaviour now |
|---|---|
| **Legacy numbers (FR-01/02)** | `student_import.execute` no longer registers file-supplied admission numbers on its own. Mapping an `admission_number` column needs `student_identifier.correct` at upload **and** at execution. The identifier keeps `source = 'MANUAL'`, a reason naming the job and source row, and a `student_identifier.legacy_registered` audit event (no value in the event). Preview reports `legacy_number_rows` and `scheme_overlap_rows`. An imported number that fits the school's active ADMISSION_NO scheme format and lies at or above the scheme's next sequence is a `NUMBER_CONFLICT` (`ADMISSION_NO_SCHEME_OVERLAP`), re-checked under the school lock at execution; numbers below the range or outside the format are accepted. The scheme, its start value and its counter are never changed and no number is skipped. |
| **Row numbers (FR-03)** | The source number is kept: CSV record start line (a quoted multi-line field counts its lines) or worksheet row number; blank rows are skipped without renumbering. |
| **No silent truncation (FR-04)** | A CSV/XLSX value beyond the header is `ROW_TOO_WIDE`; an XLSX value beyond column 40 refuses the file. Every named source column must be mapped or listed in `excluded_columns`; exclusions are returned in the job. |
| **Dates (FR-05)** | `date_format` = `ISO` (default) or `DMY`. `DD/MM/YYYY` without `DMY` is `DATE_FORMAT_NOT_SELECTED_*`. A bare number is never a date (`NUMERIC_DATE_NOT_ACCEPTED_*`). An XLSX numeric cell is a date only if its number format is a date format; serials outside 61..2958465 are `INVALID_SPREADSHEET_DATE`. |
| **Unsafe cells (FR-06)** | Text starting with `=`, `+`, `@`, TAB, CR, or `-` unless it is a plain negative number is refused; existing archive, XML, size and formula protections are unchanged. |
| **History (FR-08)** | `student_history.view` opens the interface only. Identifier events need `student_identifier.view`; enrollments, placements, subject enrollments and promotions `student_enrollment.view`; transfers, withdrawals, readmissions `student_lifecycle.view`; certificates `student_certificate.view`; identity correction reasons/actors `student.view`; import provenance `student_import.view`. Unauthorized events are omitted and not counted. |
| **Ended-school access (FR-09/10)** | Documents and guardians are Trust-level; no schema was added. A school whose record has ended sees documents and document versions created before the end of its last record's final day, and guardian/emergency-contact relationships created in that period. Contact details of a person changed after that instant are withheld (a transient copy; stored rows are never altered). A school holding a live record sees everything, as before. Downloads of historical documents are audited with `historical_access`. Limitation: the period is compared as a UTC instant against the record's end *date* (end of day). |
| **Privacy separation (FR-11)** | New permission `student_privacy.approve`. `decide` by a reviewer on an erasure assessment, or with disposition `REJECTED`, `RETAINED_UNDER_POLICY` or `PARTIALLY_FULFILLED`, moves the request to `DECISION_PROPOSED` (preparer and time recorded). A different holder of `student_privacy.approve` approves (`approve-decision`) or returns it (`return-decision`, note required); self-approval is refused (409) and by a CHECK. Routine outcomes stay single-person. |
| **Retention approval (FR-12)** | New permission `student_retention.approve`; `activate` now needs it and a different user from the preparer; new `reject` (`REJECTED`, reason, actor, time). A rejected version never activates; a revision is a new version. Approver, time and reference live on the policy version row; CHECKs require approval fields for `ACTIVE`/`RETIRED` and a distinct approver. |
| **Metadata (FR-14)** | The original file name is no longer stored or returned (`file_name` is NULL; the response field is removed). Row values are still purged at job end; audit holds no row values. |
| **Test correction (FR-07)** | The guardian-evidence test uses the real body (`outcome`) and asserts exact statuses (404 other-student relationship and foreign evidence, 403 no permission, 404 other school, 403 other trust), unchanged database state and one 200 success. |

**Database/permissions:** `student_privacy_request` gains `requires_approval`, `prepared_by_user_id`, `prepared_at`, `approved_by_user_id`, `approved_at`, `approval_note` and status `DECISION_PROPOSED`; `student_retention_policy` gains `rejected_by_user_id`, `rejected_at`, `rejection_reason` and status `REJECTED`. Catalogue 102 → 104 (student permissions 59 → 61); both new permissions are seeded to the tenant super administrator only and are not support-grantable. Grants (`infrastructure/grants/student.ps1`) and the privileges test list the new columns for the column-limited UPDATE; DELETE is still granted nowhere.

**Acer dependency:** regenerate `web/tests/contract/openapi.json` (job output loses `file_name` and gains `legacy_number_rows`, `scheme_overlap_rows`, `excluded_columns`, `date_format`; upload form gains `excluded_columns`, `date_format`; new routes `approve-decision`, `return-decision`, retention `reject`; privacy and policy outputs gain approval fields). No frontend code was changed.

**Remaining policy dependencies:** whether trust-level approvers must differ from school-level preparers beyond distinct identity; which privacy outcomes the institution wants to treat as consequential (currently the set above); and whether historical-period access should instead be driven by a recorded per-school snapshot (not needed so far).


# Addendum — STU-IMPL-008: reports, campus placement, government identifiers, regulatory mapping, data exchange (STU-015, STU-017, STU-021, STU-029)

**Status:** implemented and verified on disposable MariaDB only; **uncommitted** in the ASUS working tree. Candidate migration `0989` (descends from `0990`) is **not activated**; persistent `school_erp_dev` stays at `0990`. Backend, database and documentation only; no frontend, no `web/` change, no external integration.

## STU-015 — reports, export, dashboard (no new table)
Reports are queries over the authoritative rows (`student_school_record`, `student_identity_version`, `student_enrollment`/`_placement`, `student_withdrawal`, `student_transfer`, register identifiers); there is no reporting copy. One service (`app/students/reports.py`) builds each report once, so rows, the pagination total and the CSV export come from the same statement. Kinds: `REGISTER`, `ENROLLMENT` (on a date), `CLASS_LIST`, `SECTION_LIST`, `YEAR_ENROLLMENT`, `PLANNED`, `WITHDRAWN`, `TRANSFERS`, `DEMOGRAPHICS` (counts only). Filters: academic year, class, stream, section, campus, status, date range, as-of date. Ordering is deterministic; page size ≤ 200.
* **Permissions:** `student_report.view` plus the permission that guards the data elsewhere (`student_roster.view`, `student_enrollment.view`, `student_lifecycle.view`, `student_transfer.view`, `student.view`). Columns follow the guarding permission: names, date of birth, gender need `student.view`; admission/GR numbers need `student_identifier.view`. A past `as_of` needs `student_enrollment.history`. Government identifiers, contacts, documents and sensitive details are not report columns. A transfer row discloses a student's name only once the school holds a record of the student.
* **Report catalogue (INT-08-R1, 18 December 2026):** `GET …/student-reports` needs `student_report.view` at that school, like the reports themselves; before this it needed only an active membership.
* **Export:** `GET …/student-reports/{kind}/export` (CSV, UTF-8 with BOM, `Content-Disposition: attachment`, `no-store`). Needs `student_report.export` in addition. Bounded at 5,000 rows (refused, never truncated). Cells that start with `= + - @ TAB CR` get a leading `'`. Audit `student_report.exported` records kind, filters, columns and row count, never values. XLSX is not offered (no reusable writer exists).
* **Dashboard:** `GET …/student-reports/dashboard` (`student_report.view` only): records by status, enrollment by status/class/section/campus for a year as of a date, 30-day withdrawals and transfers, admissions by month (IST). Aggregates only.

## STU-017 — optional campus placement
No new code or table: the existing placement validation (STU-006: ACTIVE campus, an ACTIVE school–campus assignment on the date, `AcademicCampusAssociation` rules, `student_placement.manage`, history retained) is reused and exercised by new tests. Campus stays optional; a campus of another school or trust, an unassigned campus and an unknown id are refused; closed placements remain as history; the campus filter works in reports.

## STU-021 — government identifiers and regulatory mapping (`0989`)
* **`student_government_id_type`**: institution-defined (nothing built in); issuing authority, length bounds (1–64) and a character class (`NUMERIC` / `ALPHANUMERIC` / `ANY`; no institution-supplied pattern is ever run). School scope or Trust-wide (`school_id` NULL, needs the tenant-level permission).
* **`student_government_identifier`**: one CURRENT value per student, type and scope (`uq_govid_current`); a value is unique per type among CURRENT rows (`uq_govid_value`, refusal does not identify the holder). Verification (`UNVERIFIED`/`VERIFIED`/`REJECTED`, reference, actor, time), effective dates, issuing-authority reference. A **correction** supersedes the row and adds the next one (unverified, with reason and `replaces_identifier_id`); nothing is edited in place.
* **Privacy:** values are masked (last four characters) unless `student_government_id.reveal` is held **and** `reveal=true` is requested; each reveal is audited (`student_government_identifier.revealed`, no value). No search by value and no cross-student listing; identifiers are read only through a student the school may see; an ended school sees Trust-level identifiers created before its history cutoff only. Values never appear in reports, exports, audit records or errors. Known limitation: stored in clear text (at-rest encryption is infrastructure).
* **`student_regulatory_mapping`**: named, versioned (`mapping_code` + `version_number`), effective-dated definition of `{source, target, required, validation (NONE/NON_BLANK/NUMERIC/ALPHANUMERIC/DATE), max_length}` entries. Sources are an allow-list of student facts plus `GOV_ID:<type_code>`. DRAFT is editable; activation needs a basis reference and an effective date and retires the previous active version (one ACTIVE per code and scope, by constraint); an active version is immutable (next version instead). `evaluate` reports per student which required fields are missing or invalid and which sources the caller may not read (`SOURCE_NOT_PERMITTED`), never values. No live submission; no requirement is hard-coded.

## STU-029 — exchange contracts (no new table)
Code-defined, versioned schemas with fingerprints: `student.core` v1, `student.enrollment` v1, `student.guardian` v1 (no contact details), `student.regulatory` v1 (shaped by an active mapping; identifier values only with reveal). `POST …/student-exchange/export` returns canonical `student_id` records for ≤ 200 ids or a year/class/section selection (≤ 500). Fields the caller may not read are omitted and named in `omitted_fields`; a student the school cannot see and one that does not exist are the same `NOT_FOUND` entry. `POST …/student-exchange/validate` checks ≤ 500 inbound records (types, required, enums, lengths, unknown fields, visible `student_id`) with structured codes and **never applies anything**; a record without a `student_id` is classified `CANDIDATE_NEW_VIA_IMPORT` and can only be created through the STU-008 import workflow, so import authorization, duplicate and identity-review rules cannot be bypassed. Audit records carry counts and schema, never values.

## Database and permissions (`0989`)
Three tables (children first on drop). Seven permissions (catalogue 104 → 111; student permissions 61 → 68), seeded to the tenant super administrator only: `student_report.view`, `student_report.export`, `student_government_id.view`, `student_government_id.reveal`, `student_government_id.manage`, `student_regulatory.manage`, `student_exchange.use`. The downgrade refuses while any new table holds a row or a custom role holds a new permission. Grants (`infrastructure/grants/student.ps1`) give INSERT/SELECT and column-limited UPDATE (status/verification/activation columns); DELETE is granted nowhere; the privileges test lists the same columns.

## Shared-file changes (Acer integration)
New router `app/api/student_reporting.py` (registered in `app/main.py`); new routes: `student-reports` (kinds, dashboard, `{kind}`, `{kind}/export`), `student-government-id-types` (+ `/{id}/retire`), `students/{id}/government-identifiers` (+ `/{id}/correct`, `/{id}/verify`), `student-regulatory-mappings` (+ `/{id}`, `activate`, `retire`, `new-version`, `evaluate`), `student-exchange` (`schemas`, `schemas/{code}/versions/{v}`, `export`, `validate`). **Acer must regenerate `web/tests/contract/openapi.json`**; it was not regenerated here and no `web/` file was touched. Shared edits: `app/audit/events.py` (three subjects), `app/authz/permissions.py` (seven permissions), `migrations/env.py` (model import), `tests/conftest.py`, `tests/test_db_migrations.py`, `tests/test_db_privileges.py`, `tests/test_student_migrations.py`, `tests/test_org_boundaries.py`, and the two catalogue-size unit tests.

## Verification (disposable MariaDB only)
See the STU-IMPL-008 completion report for exact results. No full backend regression and no authorization sweep were run.

## Unresolved policy and regulatory dependencies (reported, not invented)
Which government identifiers a school or Trust must collect and in what format (the institution configures types; none are built in); the statutory or board reporting formats each mapping must satisfy and their effective dates; whether identifier values must be encrypted at rest; who may approve a mapping (currently one `student_regulatory.manage` holder, with the basis reference recorded); retention of identifier history; whether an XLSX export is wanted.

## STU-FE-001 — Student Management frontend (19 December 2026, Student workstream)
Scope: STU-001, STU-002, STU-003, STU-007, STU-024, STU-027 in one consolidated frontend pass. No backend, migration or OpenAPI change; no Git write.

- **Routes** (under `/trusts/[trustId]/schools/[schoolId]/students`): list, `new`, `duplicates`, `[studentId]` (tabs: Overview, Personal details, Guardians, Emergency contacts, Documents, Identity and corrections). School navigation gains "Students" (`student.view`).
- **Code:** `web/src/components/students/*`, `web/src/lib/api/students.ts` (33 typed operations), route pages, `school-nav.ts`. One small shared change: `request()` in `web/src/lib/api/client.ts` gains an opt-in `nullable` option, because the sensitive-details endpoint answers JSON `null` before a record exists. Guardian and contact lists request `include_history=true` (ended rows are hidden otherwise); a relationship is "current" only when `is_current` and `status === "ACTIVE"` (a relationship ended today is still date-current).
- **Behaviour:** list filters live in the URL; registration screens for duplicates first, a 409 fallback is handled, and acknowledging candidates needs `student_duplicate.review` and a reason; duplicate cases are decided with a reason and never merge; sensitive details load only on request (audited); contact details follow server masking; document download needs `student_document.download` separately from view; nothing protected is stored in browser storage.
- **Contract coverage:** uncovered baseline 284 → 251 (33 Student operations now called in `api-contract.test.ts`).
- **Evidence (disposable stack only):** tsc clean; ESLint clean on changed files; Vitest `students.test.tsx` 27/27, with contract, design-system and dashboard-workspaces suites 426/426; Playwright `students.spec.ts` 6/6 (desktop, with tablet/mobile and keyboard journey); regression `workspaces.spec.ts` 12/12. No full suites were run.
- **Finding for coordination (not changed here):** `DEFAULT_PRINCIPAL_PERMISSIONS` contains no student permissions; student permissions are seeded to the tenant super administrator only, so a school-level Principal role cannot see Students until a role-template decision is made.

## STU-FE-002 — Registration, numbering and imports frontend (19 December 2026, Student workstream)
Scope: STU-004, STU-005, STU-008, STU-018, STU-019 in one frontend pass. No backend, migration or OpenAPI change; no Git write.

- **Routes** (under `/trusts/[trustId]/schools/[schoolId]/students`): `numbering`, `register`, `imports`, `imports/[jobId]`; the student profile gains a "Numbers and register" tab (admission and GR numbers, history, General Register entry, readmission gate) and shows both numbers on the Overview. Entry links sit in the Students list header, each gated by its permission.
- **Code:** `web/src/lib/api/student-registers.ts` (27 operations), `web/src/components/students/{student-numbering,student-numbers,general-register,student-imports}.tsx`. One more small shared change: `client.ts` accepts `PUT` (the register-policy operation).
- **Server behaviour the UI follows:** formats are the existing school numbering schemes (`numbering.view`/`numbering.manage`); a scheme that has issued numbers can only be ended from a later date; GR numbers are issued only after the register entry exists; Finalize needs a recorded exit; the school-wide register is the REGISTER report (`student_report.view` + `student.view`, export `student_report.export`); import row values are not returned after preview, so rows show file row numbers, outcomes and reasons; an upload of the same file returns the earlier job (shown via `?replayed=1`); a file with an `admission_number` column needs `student_identifier.correct` at upload and at execute; a decision to create from a possible duplicate needs `student_duplicate.review`.
- **Not built (reported):** column mapping other than matching headings plus an exclude list; setting the school GR rule (`PUT student-register-policy`) has a client but no screen (the decision gate covers the CASE_BY_CASE path); recording a register exit belongs to STU-FE-004.
- **Contract coverage:** uncovered baseline 251 → 224 (27 operations).
- **Evidence (disposable stack only):** tsc and ESLint clean; Vitest `student-registers.test.tsx` 20/20; `tests/components` + `tests/contract` 881/881; Playwright `student-registers.spec.ts` 9/9; STU-FE-001 `students.spec.ts` regression 6/6.
