# School ERP — Product Scope and Pilot MVP

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Status:** Living product baseline. **Owner:** Product Owner. **As of:** 2026-12-10. Only changes explicitly approved by the Product Owner are binding.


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

## Pilot and shared safeguards

The [roadmap](IMPLEMENTATION-ROADMAP.md#pilot-qualification) defines the three-school synthetic pilot and release gates. The [architecture register](ARCHITECTURE-DECISIONS.md) records the tenant and school boundaries, student privacy and open technical decisions. The [automation charter](AUTOMATION-PRINCIPLES.md) specifies retry safety and the approvals and exceptions inbox.

---

## Checkpoint 004-F — Approved MVP workflow clarifications

**Binding approved scope (004-F-01 through 004-F-08):** Release 1 is staff-managed Admissions, Student Management and Student Fees; it does not include parent-operated submission or a parent portal. Role assignment is tenant/school scoped for Release 1, without department/class-specific grants. Neither school assignment nor shared tenant student identity confers automatic access to another school's records. Tenant-wide matching must expose only masked candidate matches until authorized linking or transfer. AMANEX technical support may access customer data only through explicit, scoped, time-limited, auditable and customer-visible grants.

Admissions may require a payment *before* confirmation while the applicant has no permanent Student ID. Preserve an application-linked financial identity until confirmation and thereafter without rewriting the original payment. Schools define lawful refund/retention rules for unsuccessful or withdrawn applications. Preliminary duplicate screening must happen before collecting any confirmation-dependent payment where practicable, and identity must be rechecked during confirmation. **Proposed technical mechanisms** (fee-account table, matching locks, finalization keys) remain unapproved.

Student/enrollment placement supports an optional campus, which must belong to the school under an applicable school-campus assignment. The campus never changes the student's school-level authorization boundary. Concession approval limits use the cumulative relevant effect, not individual request size alone, to prevent fragmented requests bypassing authorization. Exact stacking and allocation formulas remain open until the Student Fees gate.

Sensitive approvals escalate to a Trustee/Super Admin with permission for the action. Any fallback for cases with no other approver must be explicitly specified by action and approved separately; no broad self-approval default is introduced.

**Deferred:** public parent applications, self-service parent accounts/payments, class/department-specific role grants, complete accounting and unrelated business modules.
