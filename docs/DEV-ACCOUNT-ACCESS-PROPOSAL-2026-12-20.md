# Development-account access proposal (Trustee and Principal) — 20 December 2026

**Status: Tier A APPROVED by the Product Owner (20 December 2026, `DEV-RBAC-001`); applied and verified on 20 December 2026 (`FE-ACCESS-001-R1`); decision in section 6, results in section 7. Accepted by the Product Owner on 20 December 2026.** The text below was written as the proposal. Persistent `school_erp_dev` (revision `0043`) was read with `SELECT` only; no row was changed. Applying this needs the Product Owner's approval. It is not the comprehensive RBAC redesign (`RISK-SF-011` remains for that).

## 1. Inspected state (read-only)

| Account | Membership | Role (assignment) | Permissions |
|---|---|---|---|
| `qa.trustee` | VEENAKSHARA QA Education Trust (id 1), ACTIVE | `TENANT_SUPER_ADMIN` (system role, TENANT scope) | **124 of 124** catalogue permissions: every Trust and School permission. Nothing to change. |
| `qa.principal` | same Trust, ACTIVE | `SCHOOL_ADMINISTRATOR` (custom role id 2, assigned at SCHOOL scope to *VEENAKSHARA QA School* id 1) | **9**: `audit.view`, `campus.view`, `membership.invite_school`, `membership.view`, `organization.view`, `role.assign`, `role.view`, `school.manage`, `school.view` |

- The catalogue has 124 permissions: **104 School-applicable**, **20 Trust-only** (`organization.manage`, `school.create`, `trust_*`, `privacy_request.*`, `support_grant.*`, `campus.manage_shared`, `school_principal.manage`). The server refuses a Trust-only permission in a School assignment (`authn/service.py`), so the Principal can never hold them. That is the intended boundary.
- Role id 2 has exactly one active assignment (`qa.principal`), so editing it affects no one else. There is one School and one Trust on the persistent database.
- Platform authority is a separate identity (`dev.platform.owner`) and is not involved.

## 2. Proposed change (Principal only)

Edit the existing custom role **School Administrator** (role id 2, `PATCH /organizations/1/roles/2`, replacing its permission set) as `qa.trustee`, through the supported Roles screen or API. This uses the existing authorization framework, is audited, and needs no SQL, migration or code change.

**Tier A — recommended now, 88 additions (functional visibility):**

- Academic: `academic.view`, `academic.manage`, `academic_calendar.manage`, `academic_progression.manage`
- Campus: `campus.manage`, `campus_assignment.manage`
- Branding, committees, numbering, policy: `branding.view`, `branding.manage`, `committee.view`, `committee.manage`, `numbering.view`, `numbering.manage`, `policy.view`, `policy.manage`
- Regulatory and documents: `school_regulatory.view`, `school_regulatory.manage`, `school_regulatory.verify`, `document.view`, `document.download`, `document.manage`, `document.verify`, `document_requirement.manage`
- Students (66): `student.view`, `student.manage`, `student_academic.search`, `student_capacity.view`, `student_certificate.configure|correct|issue|view`, `student_consent.configure|record|view`, `student_document.download|manage|verify|view`, `student_duplicate.review`, `student_eligibility.evaluate|exception|manage`, `student_enrollment.history|manage|view`, `student_exchange.use`, `student_government_id.manage|view`, `student_history.view`, `student_identifier.allocate|correct|view`, `student_identity.correct`, `student_import.execute|upload|view`, `student_lifecycle.view`, `student_match.review|search`, `student_placement.manage`, `student_privacy.review|submit|view`, `student_promotion.execute|preview|review`, `student_readmission.manage`, `student_register.decide|manage`, `student_regulatory.manage`, `student_relationship.contact_view|manage|verify|view`, `student_report.export|view`, `student_retention.approve|manage|view`, `student_roster.view`, `student_sensitive.manage|view`, `student_subject.manage|view`, `student_transfer.complete|decide|request|view`, `student_withdrawal.manage`

**Tier B — 7 elevated permissions, held back unless you decide otherwise:**

| Permission | Why held | Effect of holding it back |
|---|---|---|
| `academic_capacity.approve` | Separation of duties: the Principal requests capacity plans, the Trustee approves | Principal cannot approve capacity; the Trustee does, which shows the two-person flow |
| `approval_policy.manage` | Writes approval rules that govern the School | Principal cannot create School approval rules |
| `role.manage`, `membership.manage` | Lets the Principal change roles and staff access | Principal keeps `role.view`, `role.assign`, `membership.view`, `membership.invite_school` |
| `school.administer` | Deactivates the School | Not offered to the Principal |
| `student_government_id.reveal` | Reveals government identifiers | Masked values only |
| `student_privacy.approve` | Final privacy decision | Principal can submit and review; Trustee approves |

Everything stays inside the School-1 assignment: no cross-School, cross-Trust or Platform access is granted. The Principal still holds no Trust-only permission.

**Rollback:** `PATCH` the same role back to the 9 original permissions (kept above). A separate pre-change copy of the role's permission list is exported before applying.

**How it is applied (your choice):** (a) you apply it as `qa.trustee` in the Roles screen (no credential reaches me); or (b) you authorize me to apply it through the supported API. Either way: one change, audited, then I re-check the Principal workspace in a disposable browser session. No credentials are entered by an agent without your explicit instruction.

## 3. Functionality visibility matrix

The *Principal today* column and the missing Trustee Students link describe the state **before** `FE-ACCESS-001-R1`; section 7 records the state after it.

Legend: ✔ visible and usable, ◐ visible read-only or partly, ✖ not visible, — not applicable to that workspace. "Principal today" is the current 9 permissions; "Principal after A" is Tier A applied.

### Trust workspace (Trustee)

| Area / route | Gate | Trustee | Principal today | Principal after A |
|---|---|---|---|---|
| Overview `/dashboard` | any membership | ✔ | ✔ (School Overview) | ✔ |
| Trust Profile, Legal Entity, Institutional Branding, Governance Register, Master Templates, Documents & Compliance, School Requirements | `trust_*` permissions (Trust-only), `document_requirement.manage` | ✔ | — | — |
| Schools list, onboard School | `school.view`, `school.create` | ✔ | — (own School Profile instead) | — |
| Campuses (Trust) | `campus.view`, `campus.manage_shared` | ✔ | — (School Campuses) | — |
| Staff & Invitations, Roles, Role Assignments, Super Admins | `membership.view`, `role.view`, `role.assign` | ✔ | ◐ School-applicable view | ◐ (role.manage/membership.manage held back) |
| Support Access, Privacy Requests | `support_grant.view`, `privacy_request.view` | ✔ | — | — |
| Approvals list and detail (incl. capacity summary) | membership + decision permission | ✔ decides | ◐ sees own requests | ◐ requests only (decides none) |
| My Account, Privacy Preferences | any | ✔ | ✔ | ✔ |

### School workspace (reached by the Trustee via School Profile, by the Principal via the School nav)

| Area / route under `/trusts/1/schools/1/` | Gate | Trustee | Principal today | Principal after A |
|---|---|---|---|---|
| School Profile | `school.view` | ✔ | ✔ | ✔ |
| Campuses: facilities, buildings, floors (SCH-025) | `campus.view`; manage `campus.manage` | ✔ (Trust Campuses) | ◐ view only | ✔ |
| Academic Setup: boards, templates, configurations, curriculum, years, calendars | `academic.view`; manage `academic.manage` | ✔ via School Profile | ✖ | ✔ |
| Campus and facility associations (SCH-035) | `academic.view`/`academic.manage` + `campus.view` | ✔ | ✖ | ✔ |
| Capacity planning: drafts, revise, submit (SCH-026) | `academic.view`/`academic.manage` | ✔ | ✖ | ✔ |
| Capacity approve / reject | `academic_capacity.approve` | ✔ | ✖ | ✖ (Tier B) |
| Trust Templates (School view) | `academic.view` | ✔ (Master Templates) | ✖ | ✔ |
| Regulatory Profile, Affiliations | `school_regulatory.view` | ✔ via School Profile | ✖ | ✔ |
| Compliance Documents (+ detail) | `document.view` | ✔ via School Profile | ✖ | ✔ |
| Committees and membership (SCH-028) | `committee.view` | ✔ via School Profile | ✖ | ✔ |
| School Branding (SCH-030) | `branding.view` | ✔ via School Profile | ✖ | ✔ |
| Students: list, detail, new, register, imports, duplicates, numbering | `student.view` and the `student_*` set | **✖ no navigation link** (route works by address) | ✖ | ✔ |
| Staff, Roles, Assignments (School) | `membership.view`, `role.view` | ✔ | ✔ | ✔ |
| Approvals (School view) | — | ✔ | ✔ | ✔ |
| School Settings | planned, not built | — | — | — |

## 4. Navigation gaps found (frontend, not applied)

1. **Trustee has no navigation to School Students** (`/trusts/1/schools/{id}/students`, register, imports, duplicates, numbering). The School Profile lists Academic Setup, compliance, committees and branding but not Students. Proposed: add a *Students* link (gated by `student.view`) to the Trust-side School Profile.
2. School-level Campuses and Trust Templates are reachable from the School nav only (Trustee uses the Trust-level Campuses and Master Templates); no change proposed.
3. The School nav shows an *Approvals* item to everyone, including users who cannot decide; harmless, noted.

These are frontend changes; they are not applied and need no database change.

## 5. Verification plan once approved

Apply, then re-run a disposable-browser sign-in smoke for both accounts using the existing in-memory credential approach (no password displayed), confirm every ✔ above appears, the ✖ items remain absent, and cross-Trust and Platform refusals still hold. Not run now.

## 6. Approved decision — Tier B deferral (permanent record)

The Product Owner approved Tier A and the Trustee navigation correction. The seven Tier B permissions are **explicitly deferred** from the QA Principal's expanded access:

| Permission | Deferred authority |
|---|---|
| `academic_capacity.approve` | Capacity approval |
| `approval_policy.manage` | Approval policy administration |
| `role.manage` | Role customization |
| `membership.manage` | Membership administration |
| `school.administer` | Elevated School administration |
| `student_government_id.reveal` | Unmasked government identifiers |
| `student_privacy.approve` | Student privacy-request approval |

These restrictions are **temporary development-account decisions** for the QA Principal (`qa.principal`, custom role *School Administrator*, role id 2). They are **not permanent product-wide role definitions** and do not say what a School Administrator or Principal should hold in production. All seven permissions must be explicitly reconsidered during the comprehensive RBAC initiative.

Recorded also in `ARCHITECTURE-DECISIONS.md` (`DEV-RBAC-001`), `FOUNDATION-RISKS-AND-INCIDENTS.md` (`RISK-SF-011`) and the RBAC backlog in `CURRENT-PROJECT-HANDOVER.md` §8.

## 7. Application and verification (`FE-ACCESS-001-R1`, 20 December 2026)

**Applied** to `school_erp_dev` (`0043`) with `PATCH /api/v1/organizations/1/roles/2`, from the Product Owner's signed-in `qa.trustee` session. No SQL write, migration or default-role change. *School Administrator* is a custom role (`is_system_role` false) with one active assignment, so no separate QA role was needed.

| Account | Before | After | Tier B held |
|---|---|---|---|
| `qa.trustee` (Trust scope) | 124 | 124 | all (unchanged) |
| `qa.principal` (School 1 only) | 9 | **97** (9 + 88), no Trust-wide permission | **none** |

**Audit:** `audit_event` 16, `role.permissions_updated`, SUCCESS, actor `qa.trustee` (user 4), subject role 2, correlation `ce1b8cd3-84a3-482e-9bb7-d07a1f1c91a3`, with the before and after lists.

**Screens (page loads without an error message):**

| Screens | Trustee | Principal |
|---|---|---|
| Trust workspace navigation pages | ✔ | not offered; *Privacy Requests* by address shows *Not available to your account* |
| School Profile, Academic Setup, Campuses, Trust Templates, Regulatory Profile, Affiliations, Compliance Documents, Required documents, Committees, School Branding | ✔ | ✔ |
| Students: search, register student, General Register, imports, duplicates, numbering | ✔ (through the new School Profile link) | ✔ (School navigation) |
| Staff, Roles, Role Assignments, Approvals, My Account, Privacy Preferences | ✔ | ✔ |

**Refusals as `qa.principal`** (requests built so that nothing could change even if allowed): capacity approval, role edit, member revocation, School deactivation, Trust approval rule creation, Student privacy decision approval, School-2 student search, organization 2, Trust privacy requests, support grants and the Platform API all returned `403`; School 2 returned `404`. Role 2 and the audit trail were unchanged afterwards.

**Not verified:** School-level approval rule creation (not sent: it would write if allowed) and government identifier reveal (no student records; the request returned `404`) rest on the server's effective-permission list, which holds neither. There is one Trust and one School on this database, so isolation against real second records was not exercised here. No Student record screens, capacity plans or approval decisions were exercised; management actions on the screens were not performed.

**Rollback:** as `qa.trustee`, `PATCH /api/v1/organizations/1/roles/2` with `expected_row_version` 1 and `permissions` set to the nine original codes in section 1. The before and target lists are saved outside the repository in `D:\School-ERP\Verification-Evidence\FE-ACCESS-001-R1\role-2-before-and-target.json`.
