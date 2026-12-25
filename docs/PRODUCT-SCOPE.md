# School ERP — Product Scope and Pilot MVP

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Status:** Living product baseline. **Owner:** Product Owner. **As of:** 2026-12-10; **revised 2026-12-15** (`PRODUCT-SCOPE-REVISION-001`: expanded Foundation MVP scope with 19 Trust Foundation and 35 School Foundation activities, School Foundation first; see [Foundation MVP Scope](#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001)). Only changes explicitly approved by the Product Owner are binding.


## Implementation status

For current implementation, verification, and blocker status, see [docs/completed-work/PROJECT-STATUS.md](completed-work/PROJECT-STATUS.md). (Historical 10 December 2026 foundation checkpoint snapshots were superseded by the permanent engineering knowledge base under `docs/completed-work/`.)

## Product Identity — approved 10 December 2026

The product's official name is **VEENAKSHARA** (वीणाक्षर; Gujarati વીણાક્ષર), a School Management ERP owned by AMANEX Tech Services LLP. The approved logo, colours and usage rules are in [BRAND-GUIDELINES.md](BRAND-GUIDELINES.md). Trademark registration is pending (no ™/®), domain registration is unconfirmed and no tagline is approved. The name does not change scope, the Master Product Module Catalogue, commercial packaging (still deferred) or technical identifiers; "School ERP" in historical records and code identifiers remains as written.

## Product Vision

School Management ERP is a multi-tenant, automation-first application initially designed for schools in Gujarat, India, including institutions affiliated with CBSE, CISCE (ICSE/ISC) and the Gujarat State Board (GSEB).

The product enables trustees, principals and authorized school staff to manage school operations through simple, familiar interfaces.

The fundamental product principle is **customer-controlled configuration rather than vendor-controlled configuration**.

Schools must be able to manage supported academic structures, operational policies, workflows, approval requirements, fee structures, communications and administrative settings directly through the ERP interface.

Suggested templates provide a convenient starting point, but they must not become permanent restrictions.

The system should execute routine operations automatically and involve users only when information, judgment, approval or exception handling is required.

Every consequential action must remain traceable, and applicable legal, regulatory and security requirements must be respected.

## Target Institutions

Release 1 targets:

- Standalone schools in Gujarat
- Educational trusts managing multiple schools
- Societies and educational management organizations
- CBSE-affiliated schools
- CISCE-affiliated schools offering ICSE and/or ISC
- Schools following the Gujarat State Board

A customer organization may operate one school or many schools.

Individual schools may have different academic structures, fee policies, admission processes, approval requirements and administrators.

Support for additional education boards and regions is deferred until explicitly approved.

## Product Language and Terminology

The application must use straightforward terminology familiar to Indian school administrators.

Preferred examples include:

- Pre-Primary
- Primary
- Upper Primary
- Secondary
- Higher Secondary
- Senior Secondary where appropriate
- Class
- Section
- Academic Year
- Admission
- Student
- General Register
- GR Number
- Fee Concession
- Fee Receipt
- School Leaving Certificate
- Transfer Certificate

The product must not enforce a universal academic-stage naming convention.

Each school may rename and reorganize its academic levels and departments.

Board-specific terminology should be used where appropriate, but board templates are editable starting configurations rather than rigid academic hierarchies.

Release 1 uses English for the application interface while supporting Unicode student data, names, documents and communication templates in English, Gujarati and Hindi.

## Organization and Academic Configuration

The application supports trusts, standalone schools, multiple schools under one organization, campuses and configurable administrative or academic units.

Each school may independently configure:

- Academic levels and departments
- Department names
- Class names and numbering
- Sections
- Streams
- Academic years
- Calendars
- Class progression rules
- School-specific organizational structure

No fixed relationship between an academic stage and a particular class range may be enforced merely because a school follows CBSE, CISCE or GSEB.

A school may use a suggested template and subsequently modify it.

Changes must preserve previous student enrollment, admission, fee and academic history.

A campus represents a physical location and is not necessarily equivalent to an administrative school.

## Roles, Permissions and Administration

**Platform Owner:** AMANEX manages platform provisioning, subscriptions, authorized customer onboarding and technical platform administration.

**Super Admin:** Usually a trustee. Holds trust-wide administrative authority across the organization's schools, subject to mandatory security and legal safeguards.

**Admin:** Usually a principal. Holds broad operational authority within assigned schools.

**Other Staff:** Admission officers, accountants, clerks, teachers and other institution-defined users with delegated permissions.

Job designation and ERP role are separate.

A principal may receive Super Admin authority through an explicitly authorized assignment.

The normal Admin role is designed to support almost all day-to-day school operations, with a limited set of sensitive functions reserved for elevated approval.

The approximate 95%/5% authority philosophy is not a literal permission calculation or hardcoded access matrix.

Schools may configure supported roles, permissions, approval thresholds and delegations.

A user must not receive access to another school merely because they work for a school within the same trust.

## Master Product Module Catalogue — approved 10 December 2026

This is the authoritative long-term catalogue: 4 core foundation modules, 18 business modules in five functional catalogues, 1 internal platform module (23 modules in total), 15 shared capabilities and 3 application interfaces. Catalogue inclusion does not authorize implementation, production rollout or commercial packaging. Release 1 remains the existing three primary business modules and their essential foundations/shared capabilities. Catalogue IDs identify product capabilities, not existing Excel activity IDs or physical database entities.

### Core Foundation

| ID | Module |
|---|---|
| CORE-01 | Authentication Framework |
| CORE-02 | Trust Management |
| CORE-03 | School Management |
| CORE-04 | Roles & Permissions |

### Business Module Catalogue

#### A. Student Administration & Finance

| ID | Module | Capability summary | Delivery scope |
|---|---|---|---|
| MOD-01 | Admissions Management | Enquiries, applications, offline entrance examinations, approvals and onboarding | Release 1 |
| MOD-02 | Student Management | Student profiles, guardians, General Register, enrollment, promotions, transfers, certificates and ID cards | Release 1 |
| MOD-03 | Student Fee Management | Fee structures, concessions, collections, receipts, refunds, outstanding fees and reminders | Release 1 |
| MOD-04 | Accounts & Finance | Income, expenses, accounting ledgers, financial reporting and Tally integration | Future |

#### B. Academics & Learning

| ID | Module | Capability summary | Delivery scope |
|---|---|---|---|
| MOD-05 | Academic Management | Curriculum, syllabus tracking, lesson planning and classroom activities | Future |
| MOD-06 | Student Attendance | Daily and period-wise attendance, QR, biometrics and absence notifications | Future |
| MOD-07 | Timetable Management | Automated scheduling, teacher workload balancing and substitution | Future |
| MOD-08 | Examination Management | Exam scheduling, assessments, online assessments, marks, grades, results and report cards | Future |
| MOD-09 | Homework & Assignments | Homework distribution, submissions and parent visibility | Future |

#### C. Human Resources

| ID | Module | Capability summary | Delivery scope |
|---|---|---|---|
| MOD-10 | HR Management | Employee records, employment details and staff documents | Future |
| MOD-11 | Staff Attendance & Leave Management | Employee attendance, leave balances, applications and approvals | Future |
| MOD-12 | Payroll Management | Salaries, allowances, statutory deductions and payslips | Future |

#### D. Campus Operations

| ID | Module | Capability summary | Delivery scope |
|---|---|---|---|
| MOD-13 | Transport Management | Routes, stops, vehicles, drivers, GPS tracking, charges and boarding alerts | Future |
| MOD-14 | Inventory & Asset Management | Stock records, movements, institutional assets and allocation | Future |
| MOD-15 | Gate & Security Management | Visitors, entry/exit records, gate passes and compliance documentation | Future |

#### E. Communication, Reporting & Intelligence

| ID | Module | Capability summary | Delivery scope |
|---|---|---|---|
| MOD-16 | Communication Management | Notices, announcements, parent-teacher communication and meetings | Future |
| MOD-17 | Reports & Analytics | Dashboards, operational reports, school performance and consolidated Trust reporting | Future |
| MOD-18 | AI Assistant | AI-assisted access to authorized school information and contextual assistance | Future |

Essential reporting, notifications and automation required by Release 1 remain in scope; their comprehensive business modules are future work.

### Shared Capabilities

#### A. Communication & Integrations

| ID | Capability |
|---|---|
| CAP-01 | SMS Integration |
| CAP-02 | Email Integration |
| CAP-03 | WhatsApp Integration |
| CAP-04 | Online Payment Integration |
| CAP-09 | Multilingual Communication |

#### B. Data & Document Services

| ID | Capability |
|---|---|
| CAP-05 | Excel/CSV Import & Export |
| CAP-06 | Document & PDF Generation |
| CAP-07 | ID Card Generation |
| CAP-13 | Secure Document Management |

#### C. Automation & Governance

| ID | Capability |
|---|---|
| CAP-08 | Multi-Board Support — CBSE, CISCE, GSEB |
| CAP-10 | Workflow & Approval Engine |
| CAP-11 | Automation & Scheduling Engine |
| CAP-12 | Audit & Activity History |

#### D. Hardware Integration

| ID | Capability |
|---|---|
| CAP-14 | QR Code Integration |
| CAP-15 | Biometric Integration |

### Internal Platform Administration

| ID | Module | Scope |
|---|---|---|
| PLAT-01 | Platform Administration | Internal AMANEX customer onboarding, package and subscription management, entitlements, operator administration and platform operations. |

### Application Interfaces

| ID | Application | Platform |
|---|---|---|
| APP-01 | Responsive Web ERP | Responsive web |
| APP-02 | Parent App | Android and iOS — future |
| APP-03 | Staff App | Android and iOS — future |

All interfaces use the common backend and authorization framework. Web MVP precedes native applications. The English UI and multilingual data/communication baseline remain unchanged.

### Catalogue and commercial boundaries

- Functional catalogue groups are not commercial subscription packages. Final package composition, including Admissions placement, remains undecided.
- Student Management and Student Fee Management must be sold together; neither is offered independently. Their technical domains and activity-tracker workstreams remain separate.
- Authentication, Trust and School foundations remain mandatory; roles and permissions are shared foundation controls. Platform Administration is internal, not sold to schools.
- One common application/codebase supports package-based subscriptions, including Trust-wide and school-specific entitlements. Commercial entitlement checks are independent of user permissions and tenant/school authorization. Platform Administration manages entitlements; historical data is not automatically deleted on expiry or disablement. Pricing, billing, grace periods and detailed lifecycle policies remain open; billing is separate from entitlements.
- Preserve canonical student identity and shared data services; detailed capability boundaries and package dependency rules remain for design. The earlier proposal for unrestricted individual module sales and fee-only subscriptions is superseded and must not be implemented.
- School Foundation remains the next implementation priority; full Platform Administration and entitlement management follow, before optional business-module customer acceptance. No new implementation is authorized by catalogue approval.

## Release 1 Functional Scope

The initial pilot release includes three primary modules:

1. Admissions
2. Student Management
3. Student Fee Management

Essential shared capabilities include:

- Organization and school setup
- User authentication
- Roles and permissions
- Configurable school settings
- Approval workflows
- Automation and reminders
- Audit history
- Mobile-responsive web access
- Reporting and exports
- Secure document handling

A primary module must not be declared completed merely because the supporting architecture has been approved.

## Foundation MVP Scope — revised 15 December 2026 (`PRODUCT-SCOPE-REVISION-001`)

**Status: APPROVED PRODUCT SCOPE** (Product Owner decision `G-1`, following the independent `FOUNDATION-GAP-ASSESSMENT-001` and Technical Architect review). **This section is the single authoritative definition of the Trust Foundation and School Foundation MVP activity inventory.** Other documents cross-reference it and must not restate it in full.

The Product Owner expanded the Trust and School Foundations **before** Admissions, Student Management and Student Fees, and decided that **School Foundation is completed first, then Trust Foundation** (sequence: [IMPLEMENTATION-ROADMAP.md](IMPLEMENTATION-ROADMAP.md#foundation-development-sequence--revised-15-december-2026-product-scope-revision-001)).

Including an activity in scope does **not** approve every proposed implementation detail. Detailed technical choices, legal applicability and configuration defaults remain subject to the Product Owner decisions listed in [ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md#product-scope-revision-001--expanded-foundation-scope-and-shared-service-direction-15-december-2026). Current implementation status is recorded only in [PROJECT-STATUS.md](completed-work/PROJECT-STATUS.md) and the module records. The Product Owner maintains the Excel MVP Activity Tracker.

### Activity inventory

| Foundation | Original activities | Added activities | MVP total |
|---|---|---|---|
| Trust Foundation | `TRUST-001`–`TRUST-014` (14) | `TRUST-015`–`TRUST-019` (5) | **19** |
| School Foundation | `SCH-001`–`SCH-020` (20) | `SCH-021`–`SCH-035` (15) | **35** |
| **Combined** | 34 | 20 | **54** |

Existing activity IDs, names, implementation evidence and acceptance records are kept unchanged. No activity is renumbered, merged or deleted.

**Original Trust Foundation (`TRUST-001`–`TRUST-014`):** Trust/Organization records; Trust registration and setup; Trust profile and contact details; Trust activation/deactivation; Trust Super Admin management; Trust staff memberships; Trust roles and permissions; Trust management web journeys; Trust authentication session integration; Trust sign-in and permission-aware UI; shared ERP design system and responsive UI; scoped customer-authorized support access; approval authority and separation of duties; standalone school organization onboarding.

**Original School Foundation (`SCH-001`–`SCH-020`):** Schools under a Trust; School registration and setup; School profile and contact details; School activation/deactivation; School Admin management; Principal management permissions; Campus records; School–Campus assignments; Campus assignment management APIs; academic board selection and templates; academic years and calendars; academic levels, classes, sections and streams; class progression and promotion rules; School-specific approval policies and settings; School data access and administrative workflows; historic School–Campus assignment lifecycle; School departments, streams and editable academic units; academic configuration history and effective dates; School timezone and local calendar settings; School policies and legally scoped precedence.

### Added Trust Foundation activities (MVP)

**`TRUST-015` — Legal Entity & Registration Profile.** Extends the existing Trust or organization profile with:
- Legal entity classification.
- Registration number and date, registering authority and jurisdiction.
- Registered office and correspondence address.
- Applicable PAN, TAN and GSTIN identifiers.
- Authorized institutional representatives.
- History of legal identity changes.
- Compatibility with standalone-school organizations.

No second, duplicate institutional identity is created. An identifier is never required where it does not apply to the institution's legal classification.

**`TRUST-016` — Trustees & Governing Body Register.** Records trustees, governing body members, office bearers and institutional designations. Each appointment carries:
- Tenure and effective dates.
- Status and history.
- References to supporting documents.
- An optional link to an ERP user account.

Institutional appointments **never** grant application permissions automatically. This activity reuses the shared institutional appointment architecture that School Foundation (`SCH-028`) introduces.

**`TRUST-017` — Institutional Documents & Compliance Register.** Covers trust deeds, registration certificates, institutional authorizations, resolutions and other supporting records. Each record supports:
- Configurable categories.
- Secure attachments and version history.
- Issuing authority and verification status.
- Validity period, expiry date and renewal tracking.
- A responsible officer.
- Appropriate audit and retention controls.

It reuses the common document infrastructure that `SCH-029` and `OPS-006` also need.

**`TRUST-018` — Trust-Wide Master Configuration & Templates.** Trust-owned reusable:
- Academic templates.
- Subject catalogues.
- Institutional defaults.
- Applicable operational settings.
- Policy defaults.

These support controlled versioning, publication, adoption by Schools and authorized School-specific overrides. The activity reuses the existing academic template, cloning, policy and settings infrastructure. Adopting or updating a Trust template must never silently overwrite a School's configuration. The preferred architecture for versioned academic configuration is **copy-on-adoption**.

**`TRUST-019` — Trust Branding & Official Institutional Identity.** Covers:
- Trust logos and official institutional names.
- Institutional colours.
- Letterhead information and document headers and footers.
- Contact information.
- References to authorized signatories.
- Historical branding versions.
- Controlled inheritance by Schools.

It reuses the common institutional branding architecture introduced through `SCH-030`. It does **not** authorize any change to VEENAKSHARA product branding ([BRAND-GUIDELINES.md](BRAND-GUIDELINES.md)).

### Added School Foundation activities (MVP)

**`SCH-021` — School Statutory & Regulatory Profile.** Extends the existing School profile with:
- External institutional identifiers, including UDISE+ codes and applicable board-specific identifiers.
- Establishment details.
- Management classification and School classification.
- Grade coverage.
- Educational authorities.
- Regulatory verification status.

Internal ERP identifiers (such as `school_code`) are kept distinct from external regulatory identifiers.

**`SCH-022` — Board Affiliation & Recognition History.** Records actual institutional affiliations and recognitions. Each record holds:
- Educational authority and affiliation or recognition identifier.
- Applicable educational levels.
- Effective dates and validity period.
- Renewal information and conditions.
- Status and history of changes.
- Supporting evidence.

A School may hold several affiliations where that is legitimately applicable. **Selecting an academic starter template is never proof of official board affiliation.**

**`SCH-023` — Medium of Instruction & Language Configuration.** Configurable teaching languages, associated with the relevant academic configurations, classes, sections and streams. One School may use several mediums, and past medium associations are kept. Teaching languages are separate from application localization and from language subjects.

**`SCH-024` — Subject Master & Curriculum Configuration.** Covers:
- Stable subject identities, codes and names.
- Categories.
- Mandatory and elective classification.
- Subject groups and elective combinations.
- Associations with classes and streams.
- Associations with academic configuration versions.
- Historical curriculum structures.

It reuses the existing academic configuration versioning and cloning. **Excluded:** examination processing, teacher allocation, timetabling and actual student subject enrollment.

**`SCH-025` — Campus Buildings, Rooms & Facilities Management.** Extends the Campus foundation with:
- Buildings, blocks and floors.
- Classrooms, laboratories, libraries, administrative rooms and halls.
- Configurable facility types and facility codes.
- Physical capacity and operational status.
- Ownership and history of relationships.

Shared-Campus authorization and resource-specific delegation are preserved. Facilities management stays in the Foundation MVP scope. **Excluded:** asset maintenance, depreciation and inventory management. A room of type "library" is a physical facility record, not the excluded library-management module.

**`SCH-026` — Academic Capacity & Seat Planning.** Extends section capacity with:
- Planned and approved capacity.
- Capacity specific to an academic year.
- Class and section capacity, and stream and Campus capacity where they apply.
- Effective dates, revisions and validation.
- Preserved history.

This provides the capacity configuration that Admissions will later use. **Excluded:** actual seat allocation, student enrollment, waitlists and admission reservations.

**`SCH-027` — School Working Patterns, Shifts & Calendar Configuration.** Extends the existing calendar and settings infrastructure with:
- Configurable working weekdays and alternate working patterns.
- School shifts and operating hours.
- Exceptional working days, holidays and non-working periods.
- Campus-specific patterns where applicable.
- Effective dates, School timezone awareness and preserved history.

**Excluded:** actual attendance and timetable execution.

**`SCH-028` — School Management Committees & Membership Register.** Configurable School Management Committees, Parent-Teacher Associations and other institutional committees. It covers:
- Committee types, members and office bearers.
- Designations and appointments.
- Tenure, effective dates and status.
- Supporting records.

It is built on a reusable institutional body and appointment architecture that `TRUST-016` later reuses. Committee membership **never** grants application permissions automatically.

**`SCH-029` — School Compliance Documents & Renewal Tracking.** Covers:
- Recognition certificates and affiliation documents.
- Building safety, fire safety, sanitation and drinking-water certificates where applicable.
- Other configurable compliance records.

Each record supports secure attachments, categories, versions, issuing authorities, verification, validity periods, expiry, renewal tracking and a responsible officer. It reuses the common institutional document infrastructure. A document category is never presented as universally legally mandatory unless its applicability has been verified.

**`SCH-030` — School Branding & Official Document Identity.** Covers:
- School logos and official names.
- Institutional colours.
- Letterhead information and document headers and footers.
- Contact details.
- References to authorized signatories.
- Historical branding identity.

It supports later Trust inheritance and authorized School overrides, and uses the common institutional branding architecture.

**`SCH-031` — Configurable Institutional Reference-Number Sequences.** Reusable numbering infrastructure supporting:
- Document categories.
- Configurable prefixes, suffixes and number formats.
- School-specific scope, and academic-year scope where applicable.
- Configurable reset rules.
- Concurrency-safe allocation and uniqueness.
- Audit history and history of numbering configuration.

Future Admissions, General Register, Student Management and Student Fees functionality will reuse it. Foundation implementation does **not** issue actual admission numbers, General Register numbers or financial document numbers. No universal legal rule for gap handling or resets is invented.

**`SCH-032` — Academic Year Rollover & Configuration Cloning.** Extends the existing academic configuration cloning engine. It supports controlled, selective carry-forward of:
- Academic structures, classes and sections, streams and departments.
- Subjects and curriculum.
- Working patterns and capacity settings.
- Applicable policies and progression mappings.
- Other approved foundational configurations.

Each rollover includes validation, a preview, controlled execution, idempotency and audit evidence. It **never** copies student records, financial transactions or historical operational data.

**`SCH-033` — School Setup Readiness & Onboarding Checklist.** Readiness is calculated dynamically across the applicable areas:
- Institutional profile.
- Governing appointments.
- Campus configuration.
- Academic structures, years and calendars.
- Subject configuration.
- Capacity planning.
- Institutional policies.
- Compliance documentation.

Each requirement is classified as mandatory, recommended or not applicable. Readiness can be shown per module, with actionable configuration guidance. School operations are never blocked because optional configuration is missing or because of unapproved legal requirements.

**`SCH-034` — Bulk Master Data Import & Export.** Foundational master-data import and export. It covers:
- Spreadsheet templates and field validation.
- Duplicate detection.
- Dry-run previews and row-level error reports.
- Controlled execution and idempotency.
- Authorization and audit history.
- Permission-aware export.
- Spreadsheet security.

It reuses approved shared import, document and job infrastructure where applicable. **Excluded:** student, payroll and financial transaction imports.

**`SCH-035` — Multi-Campus Academic Structure & Facility Associations.** Extends School–Campus relationships with effective-dated associations between academic configurations, levels, classes, sections and streams on one side, and assigned Campuses and applicable physical facilities on the other. Each association is validated for institutional ownership, resource authority and academic compatibility, and past location associations are kept. Campus allocation is **not** mandatory for every School or academic unit unless an approved product requirement says so.

### Shared services versus business acceptance

Several activities rely on the same technical infrastructure. That infrastructure is implemented **once** and reused, but every business activity keeps **its own** functional scope, verification evidence and completion status. The paired activities are:

| Shared infrastructure | Separate business activities |
|---|---|
| Institutional body and appointment architecture | `SCH-028`, `TRUST-016` |
| Private document service (metadata separate from file storage) | `SCH-029`, `TRUST-017`, `SCH-022` evidence, `OPS-006`, later `ADM-004`, `STU-002` |
| Institutional branding architecture | `SCH-030`, `TRUST-019` |
| Numbering infrastructure | `SCH-031`, `STU-018` (and later `STU-004`, `STU-005`, `FEE-009`) |
| Import, validation and preview framework | `SCH-034`, `OPS-010` (and later `STU-008`, `FEE-012`) |

Three statuses are kept apart:
- **Shared infrastructure completion:** the reusable service exists and is verified.
- **Module-specific adoption:** a module uses that service.
- **Module-specific business acceptance:** that module's functional scope is verified and accepted.

One never implies another. For example:
- Completing School compliance documents does not complete the Trust institutional document workflow.
- Completing the generic numbering service does not complete Student Management numbering requirements.
- Completing master-data import adapters does not complete Operational Foundation or Student Management import requirements.

### Foundation exclusions and later Trust Foundation activities

Outside the 54-activity Foundation MVP:
- Examination processing.
- Teacher allocation and timetabling.
- Attendance execution.
- Student subject enrollment.
- Actual seat allocation, waitlists and reservations.
- Asset maintenance, depreciation and inventory.
- Student, payroll and financial imports.
- Issuing actual admission, General Register or financial document numbers.
- Changes to the VEENAKSHARA product brand.

**Later Trust Foundation activities (DEFERRED, not counted in the 19):**
- **`TRUST-020` — Trust-Level Institutional Overview & Reporting Dashboard.** Consolidated institutional status, governing appointments, academic readiness, approvals, compliance renewals, and future student and financial reporting. It requires explicit Trust-wide reporting authority.
- **`TRUST-021` — Governance Meetings, Resolutions & Action Tracking.** Governing body meetings, agendas, attendance, minutes, resolutions, supporting documents, action owners, deadlines and completion tracking.
- **`TRUST-022` — Institutional Ownership & Organizational Restructuring.** History of ownership changes, institutional restructuring, mergers and controlled School transfers. Actual ownership transfers between tenants need separate architectural, legal, authorization and migration approval.

## Admissions

The Admissions module manages enquiries and applications from initial entry through approval, confirmation and student enrollment.

Each school can configure supported:

- Admission stages
- Application fields
- Required documents
- Admission checks
- Examination requirements
- Approval conditions
- Confirmation conditions
- Reminder settings
- Authorized exceptions

The system must not require the same admission process for every school.

### Admission Examination

Some schools conduct offline entrance examinations.

The ERP does not conduct the examination. It only records scheduling, completion and obtained marks.

Each school configures whether an examination is required.

If examination is required but has not been conducted, authorized staff may record its scheduled date and time. The approved automation configuration controls reminders.

Once the examination has been conducted, authorized staff enter the marks obtained.

The system automatically calculates the result from the school's configured total marks, minimum passing marks and result bands.

Staff must not need to manually select a Pass/Fail outcome.

### Configurable Examination Performance Bands

The default suggested configuration for a 100-mark examination is:

| Marks | Label | Text Color |
|---|---|---|
| 0–49 | Fail | Red |
| 50–70 | Pass | Amber |
| 71–100 | Very Good | Green |

These ranges, labels and colors are suggestions only.

Schools must be able to configure the total marks, passing threshold, performance ranges, category labels and text colors.

Both obtained marks and result labels use the configured text color.

Result labels must remain visible so that meaning is not conveyed through color alone.

Published result bands must not contain invalid boundaries, gaps or overlaps.

Changing a category label or color must not unintentionally alter the actual passing requirement.

### Examination Override

An authorized Principal/Admin may approve admission despite a failed examination, where permitted, by recording a mandatory remark.

The original marks and calculated examination result remain unchanged.

The subsequent admission decision is recorded as an approved exception.

### Admission Approval

Schools may configure automatic approval when all requirements are satisfied or manual approval by an authorized person.

Exceptions require human approval by an authorized approver.

### Admission Confirmation

Schools define the conditions required for confirming admission.

These may include admission approval, payment confirmation, document completion or other supported requirements.

Once all applicable conditions are satisfied, the ERP confirms admission automatically.

### Automatic Student Creation

Following confirmation, the ERP checks for possible existing student identities.

When no potential duplicate is identified, it creates the student record and academic enrollment automatically.

Potential duplicates require authorized review before creating or linking identities.

Existing admission information is reused without duplicate data entry.

## Student Management

The ERP maintains a persistent internal identity for each student within the relevant organization.

Student records include guardian relationships, documents, search and filters, and authorized historical corrections. Student identity is independent of school-specific admissions, GR Numbers and academic-year enrollments.

### Admission Number

School Admission Numbers are automatically generated using school-configurable numbering formats.

Schools configure prefix, suffix, starting sequence, numeric padding and supported placeholders.

Issued numbers remain unchanged and must not be reused.

### General Register and GR Number

Every confirmed school admission must have a General Register entry and a GR Number.

GR Number and Admission Number are always separate identifiers.

GR Numbers are automatically generated for new admissions using school-defined formats.

The complete GR Number is stored as alphanumeric text, even when it contains only digits.

GR Numbers must remain unique within the applicable school's General Register and must not be reused for another student.

The internal Student ID, not the GR Number, is used for database identity and relationships.

Historical GR Numbers from existing school records are preserved during data migration.

### Existing Student Imports

Support Excel and CSV imports with configurable column mapping, reusable mappings, validation, preview, approval, error reporting and audit history.

### Inter-School Transfer

Students may transfer between schools under the same trust.

The original internal Student ID is preserved.

Previous admission, GR, enrollment and fee history remain intact.

The destination school creates the appropriate new school-specific admission, GR and enrollment records.

Previous school fee liabilities must not automatically disappear or move to the destination school.

### Bulk Promotion

Schools configure class progression rules.

The ERP prepares next-year enrollments, allows review and individual exceptions, and applies approved promotions in bulk.

Historical academic-year records remain preserved.

### Withdrawal and Leaving Certificates

Schools configure withdrawal procedures, checks, approval requirements and certificate layouts.

The ERP can prepare LC/TC documents using existing student information.

Withdrawals do not delete historical student records.

### Readmission

Returning students retain their original internal Student ID and historical records.

New admission and enrollment records are created as appropriate.

GR Number handling follows applicable register requirements and must not be based on an invented universal rule.

## Student Fee Management

The ERP supports school-configurable student fee policies, automatic calculations, verified collections, controlled adjustments and complete fee history.

The module is not a full accounting or General Ledger system.

### Fee Structures

Schools define fee structures using supported criteria such as school, academic year, class and student category.

The ERP automatically assigns applicable structures to eligible students.

Authorized student-specific exceptions are supported.

### Fee Heads

Schools may create, rename, update or deactivate permitted fee heads.

Suggested templates may include Tuition Fee, Admission Fee, Term Fee and Examination Fee.

Previously issued financial records retain their historical meaning.

### Payment Schedules

Support monthly, quarterly, term-wise, annual and custom instalments.

Schools configure amounts, due dates and payment schedules.

### Concessions

Support fixed-amount and percentage concessions, configurable eligibility, automatic calculation and authorized exceptions.

Approval limits may depend on role, amount, percentage, fee category and other supported policy conditions.

For example, if a ₹10,000 fee permits only a 5% concession within a user's authority, treating ₹9,000 as full settlement requires authorization for a total concession of ₹1,000 (10%).

Accepting ₹9,000 as a partial payment against a ₹10,000 obligation is different: the remaining ₹1,000 remains outstanding.

The system must never confuse partial payment with an unauthorized concession.

### Late Fees

Schools configure permitted fixed, daily, percentage-based or other supported late-fee rules, including grace periods, caps, waivers and approvals.

The ERP calculates applicable penalties automatically.

All rules remain subject to applicable regulations.

### Payment Collection

Support permitted cash, cheque, bank transfer, UPI and payment gateway methods. Live messaging and payment integrations require separate provider selection, verification and activation approval under F04.

Schools can enable or disable supported methods.

Payment confirmation must be appropriate to the method.

An unverified transfer or uploaded payment screenshot must not automatically be treated as successful payment.

### Receipts

Generate receipts automatically after verified payment confirmation.

Schools configure receipt numbering, logos, headers, footers and supported layout fields.

Issue PDF receipts.

Preserve original issued receipts and record corrections through auditable transactions.

### Partial Payments

Allow partial payment and automatic allocation using configurable priorities.

Support authorized allocation adjustments.

### Refunds and Reversals

Support school-configurable eligibility, calculations, approval requirements, permitted methods and audit records.

Do not mark refunds completed before verified disbursement.

### Student Fee Ledger

Maintain a complete chronological record of fee obligations, payments, concessions, penalties, waivers, adjustments, refunds, reversals and opening balances.

Calculate outstanding balances from the applicable financial records.

Support authorized corrections, filters, PDF exports and Excel exports.

### Opening Balances

Existing schools may import student opening fee balances with validation, preview, approval and audit history.

### Reminders

Schools configure automated due-date and overdue reminders, recipient selection, schedules, templates and supported communication channels.

The system checks current payment status before sending reminders.

English, Gujarati and Hindi message templates are supported.

### Dashboards and Reports

Support role-based fee collection dashboards, school-wise and consolidated views, configurable filters, and PDF/Excel exports.

### Scheduled Reporting

Authorized users can configure report type, frequency, recipients and secure delivery channels.

Reports must respect the recipient's data-access permissions.

## Checkpoint 004 — Approved Technical Foundations (historical design baseline; shared foundations partly implemented)

The Product Owner approved decisions **004-A-01 through 004-E-04** on 2026-12-07. These decisions define *how* the previously approved Release 1 workflows will be supported; they do not introduce new modules or authorize application changes. The authoritative decision record is [Architecture Decisions — Checkpoint 004](ARCHITECTURE-DECISIONS.md#checkpoint-004--approved-technical-architecture-baseline).

### Organization, Schools, Campuses and Student History

- Use **one shared MariaDB database**, with server-enforced tenant ownership and permission-aware school access. A tenant is a trust/group or standalone-school organization; no data visibility arises from sharing a database.
- Schools and campuses are distinct entities linked through **many-to-many, tenant-scoped, historical assignments**. One school may use multiple campuses; one campus may serve several schools. Physical co-location never grants user permissions.
- Retain **one permanent internal student identity within a tenant**, linked to separate school-specific admission, GR and academic enrollment records. Internal identity survives same-trust transfers and readmissions without loss of history. Never infer a universal cross-tenant student identity.
- Store individual **academic-year enrollments**, including school, class, section and applicable dates; do not overwrite history when promoting, transferring, withdrawing or readmitting students.
- Maintain **three independent school-scoped numbering registers** for Admission Numbers, GR Numbers and Fee Receipt Numbers. Numbers are allocated transactionally, honor published formats, remain unique and are not reassigned. Exact GR treatment during readmission remains subject to applicable register requirements.

### Permissions, Sessions and Audit

- All backend reads, writes, exports, documents, background operations and reports must check tenant scope, school assignments and specific action permissions. UI display rules are not a substitute for backend enforcement.
- Use **configurable permission-bearing roles** with explicit tenant- or school-scoped user assignments. Job designations are not permission grants. Trustee Super Admin and school-scoped Principal Admin defaults remain as approved.
- Provide centralized authentication/session management with **secure cookies** *(the earlier "MFA for privileged users" requirement was superseded and removed by AUTH-SEC-004, 9 December 2026; see `docs/ARCHITECTURE-DECISIONS.md`)*; finalize provider and detailed safeguards during technical design.
- Capture consequential operations in **append-only audit records** with actor or service identity, action, organization/school context, timestamps, relevant changes and applied policy version. Minimize sensitive data in logs.

### Fees, Policies, APIs and Documents

- The **student-fee transaction ledger is authoritative**. Balances and dashboards derive from it or are reconciled against it. The full accounting General Ledger remains deferred.
- Keep **payment confirmation separate from payment allocation**, allowing approved partial/split allocations against fee obligations. Partial payment never automatically means a concession.
- Preserve original financial records; implement approved changes as auditable adjustments, reversals and verified refunds rather than historical overwrites.
- Use **effective-dated, versioned fee policies**. Assessed fees retain their applied-policy basis until an authorized correction occurs.
- Configure school policies through **structured validated templates**, not free-form executable scripts. Mandatory applicable regulation outranks school policy; lawful school overrides of broader defaults follow explicit precedence.
- Reuse a **central approval service/inbox** and a **durable MariaDB-backed automation mechanism with a Python scheduler/worker** across modules.
- Integrate web and backend through **versioned REST APIs with OpenAPI contracts**, consistently validating permissions and inputs.
- Store document metadata and protected access references in MariaDB; store **private file contents separately**, subject to per-request authorization. No production storage provider has yet been approved.
- Apply **ordered, version-controlled database migrations** with safe recovery planning, and deliver modules incrementally through synthetic pilot acceptance and explicit Product Owner gates.

**Status:** Architectural direction approved; exact database structures, APIs, providers, legal details and feature implementation remain pending. See the [Implementation Roadmap](IMPLEMENTATION-ROADMAP.md#checkpoint-004--architecture-documentation-and-technical-design).

## Target end-to-end pilot journey — APPROVED DIRECTION
Application submitted → automatically validated / missing items requested → configured human approval if needed → admission confirmed → duplicate check → canonical student and academic enrollment generated or routed for authorized review → fee schedule assigned → collections/receipts/due reminders/penalties handled from approved policies → principal views consolidated authorized operations and only actionable exceptions.

## Differentiation — APPROVED STRATEGY
Admissions, fee collection and reminders exist in competing ERPs. Differentiation is a **consistently self-service and dependable operating model**: institution-configurable rules, end-to-end unattended execution, visible automation results, transparent exceptions and minimum necessary manual work. Do not claim we are the first market provider of these features without evidence.

## Explicitly Deferred Functionality

The approved long-term catalogue above includes MOD-04 through MOD-18 and APP-02/APP-03 as future scope, not Release 1 commitments. Comprehensive accounting, academic operations (including online examinations), HR/payroll, transport, inventory/assets, gate/security, advanced communications, analytics and AI are not authorized for immediate implementation. Shared capabilities are delivered only to the extent required by approved release scope and separately authorized integration work.

Library, hostel, CCTV, standalone learning management, virtual classrooms and dedicated driver mobile applications are excluded from the current catalogue. Procurement and supplier management are not separately approved catalogue modules. Additional board extensions, unrestricted workflow builders and sophisticated autonomous AI automation remain outside Release 1. Recording offline admission examination status and marks remains part of Admissions.

No deferred or excluded capability may be implemented without separate authorization.

**Clarification (15 December 2026, `PRODUCT-SCOPE-REVISION-001`):** the expanded Foundation activities are approved MVP scope. They do not authorize the deferred business modules above:
- `SCH-025` facility records are not inventory, asset or library management.
- `SCH-024` subjects are not examinations or academic operations.
- `SCH-027` working patterns are not attendance or timetabling.

`TRUST-020`–`TRUST-022` are deferred (see [Foundation exclusions and later Trust Foundation activities](#foundation-exclusions-and-later-trust-foundation-activities)).

**Scope extension (23 December 2026, APPROVED by the Product Owner, `RBAC-014-R2-S1`):** teaching assignments (Class Teacher and Subject Teacher per academic year, class, section and subject) and, in later separately authorized stages, assignment-based and configurable record-level viewing under `RBAC-014`. This narrows the "teacher allocation" exclusion above to this record of responsibility. Timetabling, workload balancing, substitution, attendance and examination processing remain excluded.

**RBAC scope reconciliation (25 December 2026, APPROVED, `DEC-RBAC-FE-CLOSURE-001`):** designation integration and the staff-transfer workflow pass to the future Employee Management module; Examination, Attendance and Results record-level authorization, and each future subscribable module's entitlement integration, are accepted with those modules; the phone icon rail redesign is a separate shell activity. None of these is implemented. Detail: [architecture register](ARCHITECTURE-DECISIONS.md#dec-rbac-fe-closure-001--rbac-final-scope-reconciliation-25-december-2026-approved-by-the-product-owner-recorded-under-rbac-fe-final-closure-001).

## Pilot and shared safeguards

The [roadmap](IMPLEMENTATION-ROADMAP.md#pilot-qualification) defines the three-school synthetic pilot and release gates. The [architecture register](ARCHITECTURE-DECISIONS.md) records the tenant and school boundaries, student privacy and open technical decisions. The [automation charter](AUTOMATION-PRINCIPLES.md) specifies retry safety and the approvals and exceptions inbox.

---

## Checkpoint 004-F — Approved MVP workflow clarifications

**Binding approved scope (004-F-01 through 004-F-08):** Release 1 is staff-managed Admissions, Student Management and Student Fees; it does not include parent-operated submission or a parent portal. Role assignment is tenant/school scoped for Release 1, without department/class-specific grants. Neither school assignment nor shared tenant student identity confers automatic access to another school's records. Tenant-wide matching must expose only masked candidate matches until authorized linking or transfer. AMANEX technical support may access customer data only through explicit, scoped, time-limited, auditable and customer-visible grants.

Admissions may require a payment *before* confirmation while the applicant has no permanent Student ID. Preserve an application-linked financial identity until confirmation and thereafter without rewriting the original payment. Schools define lawful refund/retention rules for unsuccessful or withdrawn applications. Preliminary duplicate screening must happen before collecting any confirmation-dependent payment where practicable, and identity must be rechecked during confirmation. **Proposed technical mechanisms** (fee-account table, matching locks, finalization keys) remain unapproved.

Student/enrollment placement supports an optional campus, which must belong to the school under an applicable school-campus assignment. The campus never changes the student's school-level authorization boundary. Concession approval limits use the cumulative relevant effect, not individual request size alone, to prevent fragmented requests bypassing authorization. Exact stacking and allocation formulas remain open until the Student Fees gate.

Sensitive approvals escalate to a Trustee/Super Admin with permission for the action. Any fallback for cases with no other approver must be explicitly specified by action and approved separately; no broad self-approval default is introduced.

**Deferred:** public parent applications, self-service parent accounts/payments, class/department-specific role grants, complete accounting and unrelated business modules.
