# RBAC permission and role catalogue (generated from source, 22 December 2026; `0048` additions 23 December 2026)

Reference only. Source of truth: `backend/app/authz/permissions.py` and `templates.py`. Permission-to-API relationships: `RBAC-DB-BE-REMEDIATION-001-R1-PERMISSION-API-MAPPING-20261222.csv` (609 operations) and `RBAC-014-R2-PERMISSION-API-MAPPING-20261223.csv` (the 22 added by `RBAC-014-R2`), both in the Reports folder.

## 1. Permissions (129)

Scope: S = School-applicable, T = Trust only. Flags: P protected governance, A access administration, D sensitive data, G governed approval (static list; active approval rules add more at run time). Delegation: E eligible, M needs `access_admin.manage`, X prohibited. Eligibility is never a guarantee.

| Code | Module | Scope | Flags | Delegation | Description |
|---|---|---|---|---|---|
| `academic.manage` | SCHOOL_FOUNDATION | S | — | E | Manage academic configurations, templates, hierarchy, departments and streams |
| `academic.view` | SCHOOL_FOUNDATION | S | — | E | View academic structure, years, calendars and templates |
| `academic_calendar.manage` | SCHOOL_FOUNDATION | S | — | E | Manage academic years, terms and calendar entries |
| `academic_capacity.approve` | SCHOOL_FOUNDATION | S | G | X | Approve or retire approved academic capacity plans |
| `academic_progression.manage` | SCHOOL_FOUNDATION | S | — | E | Configure academic class progression and promotion rules |
| `access_admin.manage` | RBAC_GOVERNANCE | T | P | X | Appoint and remove permission administrators (holders of role.manage or role.assign) |
| `approval_policy.manage` | RBAC_GOVERNANCE | S | — | E | Configure and activate school or trust approval policies |
| `audit.view` | RBAC_GOVERNANCE | S | — | E | View the audit and security history |
| `branding.manage` | SCHOOL_FOUNDATION | S | — | E | Manage and activate institutional branding profiles |
| `branding.view` | SCHOOL_FOUNDATION | S | — | E | View institutional branding profiles |
| `campus.manage` | SCHOOL_FOUNDATION | S | — | E | Add and change campuses |
| `campus.manage_shared` | SCHOOL_FOUNDATION | T | — | E | Change shared campuses and their lifecycle |
| `campus.view` | SCHOOL_FOUNDATION | S | — | E | View campuses and school-campus history |
| `campus_assignment.manage` | SCHOOL_FOUNDATION | S | — | E | Assign, end and cancel school-campus use |
| `committee.manage` | SCHOOL_FOUNDATION | S | — | E | Manage school committees and committee appointments |
| `committee.view` | SCHOOL_FOUNDATION | S | — | E | View school committees and appointment register |
| `document.download` | SCHOOL_FOUNDATION | S | — | E | Download institutional document file bytes |
| `document.manage` | SCHOOL_FOUNDATION | S | — | E | Upload, version, link and retire institutional documents |
| `document.verify` | SCHOOL_FOUNDATION | S | — | E | Record verification status on compliance documents |
| `document.view` | SCHOOL_FOUNDATION | S | — | E | View institutional document metadata and compliance register |
| `document_requirement.manage` | SCHOOL_FOUNDATION | S | — | E | Define, activate, supersede and retire compliance document requirements |
| `membership.invite_school` | RBAC_GOVERNANCE | S | — | E | Invite staff into an assigned school |
| `membership.manage` | RBAC_GOVERNANCE | S | — | E | Add, suspend and remove members |
| `membership.remove_school` | RBAC_GOVERNANCE | S | — | E | Remove staff assignments from an assigned school |
| `membership.view` | RBAC_GOVERNANCE | S | — | E | View members |
| `numbering.manage` | SCHOOL_FOUNDATION | S | — | E | Configure and activate reference-number schemes |
| `numbering.view` | SCHOOL_FOUNDATION | S | — | E | View reference-number schemes and non-consuming previews |
| `organization.manage` | TRUST_FOUNDATION | T | — | E | Change organization details |
| `organization.view` | TRUST_FOUNDATION | S | — | E | View the organization |
| `policy.manage` | SCHOOL_FOUNDATION | S | — | E | Create, edit, activate and retire institutional policies and settings |
| `policy.view` | SCHOOL_FOUNDATION | S | — | E | View institutional policies, settings and approval policies |
| `privacy_request.manage` | TRUST_FOUNDATION | T | — | E | Handle data-rights and grievance requests |
| `privacy_request.view` | TRUST_FOUNDATION | T | — | E | View data-rights and grievance requests |
| `role.assign` | RBAC_GOVERNANCE | S | A | M | Give and withdraw roles, within one's own permissions |
| `role.manage` | RBAC_GOVERNANCE | S | A | M | Define roles and their permissions |
| `role.view` | RBAC_GOVERNANCE | S | — | E | View roles and who holds them |
| `school.administer` | SCHOOL_FOUNDATION | S | — | E | Change a school's code or historical operational records |
| `school.create` | SCHOOL_FOUNDATION | T | — | E | Add a school |
| `school.manage` | SCHOOL_FOUNDATION | S | — | E | Change a school's names and contact details |
| `school.view` | SCHOOL_FOUNDATION | S | — | E | View schools |
| `school_lifecycle.manage` | SCHOOL_FOUNDATION | T | — | E | Activate or deactivate a school (Trust-level governance) |
| `school_principal.manage` | SCHOOL_FOUNDATION | T | P | X | Appoint and remove a school's governing Principal |
| `school_regulatory.manage` | SCHOOL_FOUNDATION | S | — | E | Manage school statutory profile, external identifiers and affiliations |
| `school_regulatory.verify` | SCHOOL_FOUNDATION | S | — | E | Record verification status on school regulatory and affiliation records |
| `school_regulatory.view` | SCHOOL_FOUNDATION | S | — | E | View school statutory profile, external identifiers and affiliations |
| `student.manage` | STUDENT_MANAGEMENT | S | — | E | Create students and change their personal details |
| `student.view` | STUDENT_MANAGEMENT | S | — | E | View students and their personal details |
| `student_academic.search` | STUDENT_MANAGEMENT | S | — | E | Search students by academic year, enrollment status, class, section, stream and campus |
| `student_capacity.view` | STUDENT_MANAGEMENT | S | — | E | See approved capacity and the seats taken or reserved in an academic year |
| `student_certificate.configure` | STUDENT_MANAGEMENT | S | — | E | Configure and approve the school's certificate formats |
| `student_certificate.correct` | STUDENT_MANAGEMENT | S | — | E | Correct, reissue or void an issued certificate with a recorded reason |
| `student_certificate.issue` | STUDENT_MANAGEMENT | S | — | E | Issue a leaving or transfer certificate for a student who has left the school |
| `student_certificate.view` | STUDENT_MANAGEMENT | S | — | E | View issued leaving and transfer certificates and their versions |
| `student_consent.configure` | STUDENT_MANAGEMENT | S | — | E | Configure the school's student data processing purposes and grounds |
| `student_consent.record` | STUDENT_MANAGEMENT | S | — | E | Record, change or withdraw a student's consent decision |
| `student_consent.view` | STUDENT_MANAGEMENT | S | — | E | View student consent purposes and recorded consent decisions |
| `student_document.download` | STUDENT_MANAGEMENT | S | — | E | Download student document file bytes |
| `student_document.manage` | STUDENT_MANAGEMENT | S | — | E | Upload, version and retire student documents |
| `student_document.verify` | STUDENT_MANAGEMENT | S | — | E | Record verification status on student documents |
| `student_document.view` | STUDENT_MANAGEMENT | S | — | E | View student document metadata |
| `student_duplicate.review` | STUDENT_MANAGEMENT | S | — | E | Review and decide possible duplicate students |
| `student_eligibility.evaluate` | STUDENT_MANAGEMENT | S | — | E | Evaluate whether a student may enter or activate an enrollment |
| `student_eligibility.exception` | STUDENT_MANAGEMENT | S | — | E | Record or revoke an exception to a school eligibility rule for one enrollment |
| `student_eligibility.manage` | STUDENT_MANAGEMENT | S | — | E | Configure the school's own enrollment eligibility rules |
| `student_enrollment.history` | STUDENT_MANAGEMENT | S | — | E | View a student's earlier enrollments and placement history |
| `student_enrollment.manage` | STUDENT_MANAGEMENT | S | — | E | Enroll a student in an academic year, change its administrative details and end it |
| `student_enrollment.view` | STUDENT_MANAGEMENT | S | — | E | View a student's current academic enrollment and list the students enrolled in a year |
| `student_exchange.use` | STUDENT_MANAGEMENT | S | — | E | Export and validate student data through the versioned exchange contracts |
| `student_government_id.manage` | STUDENT_MANAGEMENT | S | — | E | Record, correct and verify government student identifiers and define their types |
| `student_government_id.reveal` | STUDENT_MANAGEMENT | S | D | E | See government student identifier values unmasked |
| `student_government_id.view` | STUDENT_MANAGEMENT | S | — | E | View government student identifiers, masked, and their correction history |
| `student_history.view` | STUDENT_MANAGEMENT | S | — | E | View a student's consolidated institutional history at the school |
| `student_identifier.allocate` | STUDENT_MANAGEMENT | S | — | E | Issue admission and GR numbers from the school's numbering schemes |
| `student_identifier.correct` | STUDENT_MANAGEMENT | S | — | E | Correct or manually issue a student's admission or GR number with a recorded reason |
| `student_identifier.view` | STUDENT_MANAGEMENT | S | — | E | View student admission and GR numbers and register entries |
| `student_identity.correct` | STUDENT_MANAGEMENT | S | — | E | Correct a student's identity attributes with a recorded reason |
| `student_import.execute` | STUDENT_MANAGEMENT | S | — | E | Approve and execute a prepared student import |
| `student_import.upload` | STUDENT_MANAGEMENT | S | — | E | Upload a student file and prepare an import preview |
| `student_import.view` | STUDENT_MANAGEMENT | S | — | E | View student import jobs and their row outcomes at the school |
| `student_lifecycle.view` | STUDENT_MANAGEMENT | S | — | E | View a student's lifecycle history at the school (transfers, withdrawals, certificates, readmissions) |
| `student_match.review` | STUDENT_MANAGEMENT | S | — | E | Review and decide possible cross-school identity matches |
| `student_match.search` | STUDENT_MANAGEMENT | S | — | E | Search for masked possible matches of a student in other schools of the trust |
| `student_placement.manage` | STUDENT_MANAGEMENT | S | — | E | Place a student in a class, stream, section and campus and change that placement |
| `student_privacy.approve` | STUDENT_MANAGEMENT | S | G | X | Approve or return a consequential student privacy decision prepared by someone else |
| `student_privacy.review` | STUDENT_MANAGEMENT | S | — | E | Verify, prepare decisions on and complete student privacy requests |
| `student_privacy.submit` | STUDENT_MANAGEMENT | S | — | E | Register a student privacy request on behalf of a requester |
| `student_privacy.view` | STUDENT_MANAGEMENT | S | — | E | View student privacy requests |
| `student_promotion.execute` | STUDENT_MANAGEMENT | S | — | E | Execute a prepared promotion batch (creates planned enrollments) |
| `student_promotion.preview` | STUDENT_MANAGEMENT | S | — | E | Preview and prepare a bulk promotion of students into the next academic year |
| `student_promotion.review` | STUDENT_MANAGEMENT | S | — | E | Approve or reject a promotion that needs review, with a recorded reason |
| `student_readmission.manage` | STUDENT_MANAGEMENT | S | — | E | Readmit a student who has left the school, with a recorded decision |
| `student_register.decide` | STUDENT_MANAGEMENT | S | G | X | Set the school's GR rule for returning students and decide individual cases |
| `student_register.manage` | STUDENT_MANAGEMENT | S | — | E | Establish, finalize and record exit references on General Register entries |
| `student_regulatory.manage` | STUDENT_MANAGEMENT | S | — | E | Define, activate and evaluate regulatory mappings of student information |
| `student_relationship.contact_view` | STUDENT_MANAGEMENT | S | D | E | See unmasked guardian and emergency-contact details |
| `student_relationship.manage` | STUDENT_MANAGEMENT | S | — | E | Maintain related persons, guardian relationships and emergency contacts |
| `student_relationship.verify` | STUDENT_MANAGEMENT | S | — | E | Record verification of a guardian relationship |
| `student_relationship.view` | STUDENT_MANAGEMENT | S | — | E | View parents, guardians and emergency contacts of students |
| `student_report.export` | STUDENT_MANAGEMENT | S | — | E | Export a student report as a file (also needs the report's own view permissions) |
| `student_report.view` | STUDENT_MANAGEMENT | S | — | E | View student reports and the student dashboard for the school |
| `student_retention.approve` | STUDENT_MANAGEMENT | S | G | X | Approve or reject a retention policy prepared by someone else |
| `student_retention.manage` | STUDENT_MANAGEMENT | S | — | E | Prepare retention policies and place or release holds |
| `student_retention.view` | STUDENT_MANAGEMENT | S | — | E | View retention policies, holds and retention evaluations |
| `student_roster.view` | STUDENT_MANAGEMENT | S | — | E | View academic rosters by year, class, section, stream and campus, now or as of a date |
| `student_sensitive.manage` | STUDENT_MANAGEMENT | S | D | E | Change a student's sensitive personal details |
| `student_sensitive.view` | STUDENT_MANAGEMENT | S | D | E | View a student's sensitive personal details |
| `student_subject.manage` | STUDENT_MANAGEMENT | S | — | E | Assign, change and end a student's subjects |
| `student_subject.view` | STUDENT_MANAGEMENT | S | — | E | View the subjects a student takes in an enrollment |
| `student_transfer.complete` | STUDENT_MANAGEMENT | S | — | E | Complete an accepted transfer: close the source record and open the destination record |
| `student_transfer.decide` | STUDENT_MANAGEMENT | S | G | X | Accept or reject an incoming student transfer for the destination school |
| `student_transfer.request` | STUDENT_MANAGEMENT | S | — | E | Request, or cancel the request for, a transfer of a student to another school of the trust |
| `student_transfer.view` | STUDENT_MANAGEMENT | S | — | E | View student transfer requests that involve the school |
| `student_withdrawal.manage` | STUDENT_MANAGEMENT | S | — | E | Withdraw a student from the school with a leaving date and reason |
| `support_grant.authorize` | PLATFORM_ADMIN | T | — | E | Grant and revoke vendor support access |
| `support_grant.view` | PLATFORM_ADMIN | T | — | E | View support access granted to the vendor |
| `teaching_assignment.manage` | SCHOOL_FOUNDATION | S | D | X | Assign teachers to classes and subjects |
| `teaching_assignment.view` | SCHOOL_FOUNDATION | S | — | E | View teaching assignments |
| `trust_branding.manage` | TRUST_FOUNDATION | T | — | E | Manage, activate and retire Trust branding and upload the Trust logo |
| `trust_branding.view` | TRUST_FOUNDATION | T | — | E | View Trust branding, official institutional identity and the Trust logo |
| `trust_document.download` | TRUST_FOUNDATION | T | — | E | Download Trust document file content, including earlier versions |
| `trust_document.manage` | TRUST_FOUNDATION | T | — | E | Record, update, renew, link, replace and retire Trust documents |
| `trust_document.view` | TRUST_FOUNDATION | T | — | E | View the Trust document register and its metadata (not file content) |
| `trust_governance.manage` | TRUST_FOUNDATION | T | — | E | Manage the Trust governance register: governing bodies, members and appointments |
| `trust_governance.view` | TRUST_FOUNDATION | T | — | E | View the Trust governance register: governing bodies, members and appointments |
| `trust_legal.manage` | TRUST_FOUNDATION | T | — | E | Record legal entity amendments and manage statutory identifiers |
| `trust_legal.verify` | TRUST_FOUNDATION | T | — | E | Record verification of the legal entity profile and statutory identifiers |
| `trust_legal.view` | TRUST_FOUNDATION | T | — | E | View the organization's legal entity profile and statutory identifiers (masked) |
| `trust_template.manage` | TRUST_FOUNDATION | T | — | E | Create, edit, publish and retire Trust-owned academic templates |
| `trust_template.view` | TRUST_FOUNDATION | T | — | E | View Trust-owned academic templates and their adoption history |

No permission exists for Admissions, Fees or any other unavailable module. Proposed concepts below are not codes.

## 2. Implemented product role templates (8)

### `SCHOOL_PRINCIPAL` — School Principal (SCHOOL, 97 permissions)

Comprehensive ordinary School and Student operational authority plus School-local role and staff administration. Excludes Trust-only governance, approval policy administration, unmasked government ID reveal, and consequential privacy approvals.

`academic.manage`, `academic.view`, `academic_calendar.manage`, `academic_capacity.approve`, `academic_progression.manage`, `audit.view`, `branding.manage`, `branding.view`, `campus.manage`, `campus.view`, `campus_assignment.manage`, `committee.manage`, `committee.view`, `document.download`, `document.manage`, `document.verify`, `document.view`, `document_requirement.manage`, `membership.invite_school`, `membership.remove_school`, `membership.view`, `numbering.manage`, `numbering.view`, `organization.view`, `policy.manage`, `policy.view`, `role.assign`, `role.manage`, `role.view`, `school.administer`, `school.manage`, `school.view`, `school_regulatory.manage`, `school_regulatory.verify`, `school_regulatory.view`, `student.manage`, `student.view`, `student_academic.search`, `student_capacity.view`, `student_certificate.configure`, `student_certificate.correct`, `student_certificate.issue`, `student_certificate.view`, `student_consent.record`, `student_consent.view`, `student_document.download`, `student_document.manage`, `student_document.verify`, `student_document.view`, `student_duplicate.review`, `student_eligibility.evaluate`, `student_eligibility.exception`, `student_eligibility.manage`, `student_enrollment.history`, `student_enrollment.manage`, `student_enrollment.view`, `student_government_id.manage`, `student_government_id.view`, `student_history.view`, `student_identifier.allocate`, `student_identifier.correct`, `student_identifier.view`, `student_identity.correct`, `student_import.execute`, `student_import.upload`, `student_import.view`, `student_lifecycle.view`, `student_match.review`, `student_match.search`, `student_placement.manage`, `student_privacy.review`, `student_privacy.submit`, `student_privacy.view`, `student_promotion.execute`, `student_promotion.preview`, `student_promotion.review`, `student_readmission.manage`, `student_register.decide`, `student_register.manage`, `student_regulatory.manage`, `student_relationship.contact_view`, `student_relationship.manage`, `student_relationship.verify`, `student_relationship.view`, `student_report.export`, `student_report.view`, `student_retention.manage`, `student_retention.view`, `student_roster.view`, `student_sensitive.view`, `student_subject.manage`, `student_subject.view`, `student_transfer.complete`, `student_transfer.decide`, `student_transfer.request`, `student_transfer.view`, `student_withdrawal.manage`

### `SCHOOL_OPERATIONAL_ADMIN` — School Operational Administrator (SCHOOL, 20 permissions)

Day-to-day School profile, campus, facilities, committee, document, branding, numbering, and regulatory administration without role or sensitive student access.

`academic.view`, `audit.view`, `branding.manage`, `branding.view`, `campus.manage`, `campus.view`, `campus_assignment.manage`, `committee.manage`, `committee.view`, `document.download`, `document.manage`, `document.view`, `numbering.manage`, `numbering.view`, `organization.view`, `policy.view`, `school.manage`, `school.view`, `school_regulatory.manage`, `school_regulatory.view`

### `SCHOOL_ACCESS_ADMIN` — School Access Administrator (SCHOOL, 9 permissions)

Explicitly authorized School-local role, assignment, and staff access administration within one School. Confers no Trust-wide or operational student data access.

`audit.view`, `membership.invite_school`, `membership.remove_school`, `membership.view`, `organization.view`, `role.assign`, `role.manage`, `role.view`, `school.view`

### `ACADEMIC_COORDINATOR` — Academic Coordinator (SCHOOL, 15 permissions)

Academic structure, curriculum, calendars, progression rules, subject assignments, rosters, and capacity visibility without capacity approval or administrative access.

`academic.manage`, `academic.view`, `academic_calendar.manage`, `academic_progression.manage`, `campus.view`, `school.view`, `student.view`, `student_academic.search`, `student_capacity.view`, `student_enrollment.history`, `student_enrollment.view`, `student_report.view`, `student_roster.view`, `student_subject.manage`, `student_subject.view`

### `STUDENT_REGISTRATION_OFFICER` — Student Registration Officer (SCHOOL, 23 permissions)

Student intake, guardian relationships, document uploads, duplicate review, identifier allocation, enrollment, placement, and import preparation.

`academic.view`, `numbering.view`, `school.view`, `student.manage`, `student.view`, `student_academic.search`, `student_capacity.view`, `student_document.download`, `student_document.manage`, `student_document.view`, `student_duplicate.review`, `student_eligibility.evaluate`, `student_enrollment.manage`, `student_enrollment.view`, `student_identifier.allocate`, `student_identifier.view`, `student_import.upload`, `student_import.view`, `student_placement.manage`, `student_relationship.manage`, `student_relationship.verify`, `student_relationship.view`, `student_roster.view`

### `STUDENT_RECORDS_ADMIN` — Student Records Administrator (SCHOOL, 21 permissions)

General Register maintenance, certificates, transfers, withdrawals, readmissions, student lifecycle history, and reporting within one School.

`academic.view`, `numbering.view`, `school.view`, `student.view`, `student_academic.search`, `student_certificate.issue`, `student_certificate.view`, `student_document.download`, `student_document.view`, `student_enrollment.history`, `student_enrollment.view`, `student_history.view`, `student_identifier.view`, `student_lifecycle.view`, `student_readmission.manage`, `student_register.manage`, `student_report.view`, `student_roster.view`, `student_transfer.request`, `student_transfer.view`, `student_withdrawal.manage`

### `SCHOOL_PRIVACY_OFFICER` — School Privacy Officer (SCHOOL, 13 permissions)

Student consent configuration, privacy-request intake/review/approval, and retention policy governance within one School (independent approval rules still apply).

`audit.view`, `school.view`, `student.view`, `student_consent.configure`, `student_consent.record`, `student_consent.view`, `student_privacy.approve`, `student_privacy.review`, `student_privacy.submit`, `student_privacy.view`, `student_retention.approve`, `student_retention.manage`, `student_retention.view`

### `TRUST_COMPLIANCE_GOVERNANCE` — Trust Compliance & Governance Officer (TENANT, 16 permissions)

Trust-level legal entity profile, governing body register, Trust document register, data-rights requests, and read-only view of Trust branding, templates, and Schools.

`audit.view`, `campus.view`, `organization.view`, `privacy_request.manage`, `privacy_request.view`, `school.view`, `trust_branding.view`, `trust_document.download`, `trust_document.manage`, `trust_document.view`, `trust_governance.manage`, `trust_governance.view`, `trust_legal.manage`, `trust_legal.verify`, `trust_legal.view`, `trust_template.view`

## 3. Institutional responsibilities (reference)

Institutions configure their own roles; none of these is a required hierarchy. A designation or title never confers access.

| Responsibility | Implemented template to start from | Status |
|---|---|---|
| Trust governance and compliance | `TRUST_COMPLIANCE_GOVERNANCE` | implemented |
| Class Teacher and Subject Teacher | none, by decision (`DEC-RBAC-014-R2`) | implemented as teaching assignments, not roles; an assignment grants no permission |
| School leadership | `SCHOOL_PRINCIPAL` | implemented |
| School access administration | `SCHOOL_ACCESS_ADMIN` | implemented |
| School administration and operations | `SCHOOL_OPERATIONAL_ADMIN` | implemented |
| Academic coordination | `ACADEMIC_COORDINATOR` | implemented |
| Student records | `STUDENT_RECORDS_ADMIN` | implemented |
| Student registration | `STUDENT_REGISTRATION_OFFICER` | implemented |
| Student privacy | `SCHOOL_PRIVACY_OFFICER` | implemented |
| Admissions officer and admissions approver | none | **proposed**; future module, no permissions |
| Fee cashier, accountant and concession approver | none | **proposed**; future module, no permissions |
| Examination, transport, library and HR responsibilities | none | **proposed**; outside the MVP, no permissions |
