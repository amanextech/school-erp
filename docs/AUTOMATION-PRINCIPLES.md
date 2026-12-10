# School ERP — Automation and Business Policy Charter

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Status:** Checkpoint 003-D principles approved; MariaDB-backed durable event/job mechanism approved by 004-D-03; implementation libraries, locking and retries remain subject to technical design. **As of:** 2026-12-07.


## Automation-First, Human-by-Exception

School Management ERP shall automate routine operations whenever sufficient information and an approved policy are available.

The system must not require staff to perform repetitive activities that can be reliably completed using existing records and deterministic rules.

Human participation is required when:

- Information is missing
- Approval is mandatory
- A potential duplicate or inconsistency is detected
- A regulatory or security condition requires review
- An exception or dispute exists
- The system cannot safely complete an action automatically

The objective is not to eliminate every user interaction, but to eliminate unnecessary user interaction.

## Configuration and Execution

School-defined settings determine how supported business operations behave.

The execution engine applies the currently valid, approved policy to relevant events and scheduled activities.

Configuration must remain separate from execution.

Editing a school rule does not directly execute historical financial changes.

Rules shall support appropriate:

- Validation
- Versioning
- Effective dates
- Approval requirements
- Preview or impact assessment
- Publication
- Execution history

Mandatory regulatory or security constraints remain enforceable independently of school configuration.

The Business Rules / Policy Engine determines eligibility, scope, amounts and approval requirements from validated, typed settings. The separate Automation Engine executes the approved actions on events or schedules. Authorized users may preview, pause and publish supported policies. Use dated versions and compensating corrections where appropriate. User-supplied executable code is outside supported configuration.

## Module-aware shared services — 10 December 2026

The [approved product catalogue](PRODUCT-SCOPE.md#master-product-module-catalogue--approved-10-december-2026) identifies reusable Workflow & Approval Engine (CAP-10), Automation & Scheduling Engine (CAP-11) and Audit & Activity History (CAP-12), together with communication, data/document and integration capabilities. Reuse these across business modules rather than duplicating engines. Essential Release 1 behavior remains in scope; future catalogue modules are not authorized for implementation now.

When optional business-module entitlements are implemented through Platform Administration, workers, scheduled jobs, approvals, reports and exports must enforce applicable entitlement scope independently of user/service permissions and tenant/school checks. Queued work must not bypass current entitlement checks. Policies for completing existing financial or legal obligations after expiry remain open; preserve records and existing mandatory safeguards. Final package composition, pricing and lifecycle policies are not established by this charter.

## Shared Approval Engine

One common approval capability shall serve Admissions, Student Management, Student Fees and future modules.

Approval requests shall include:

- Request type
- Requesting user
- Organization and school scope
- Relevant record
- Requested action
- Original and proposed values where applicable
- Reason
- Required approval authority
- Current status
- Decision history

Supported decisions include approval and rejection, with remarks required according to policy.

Sensitive overrides require a mandatory reason.

An authorized decision shall update the central approval record and automatically continue or terminate the associated workflow as appropriate.

Privilege boundaries and separation-of-duties rules remain enforceable.

Schools configure conditions, authority limits, escalation and supported multi-level approval. The common Operations Inbox tracks owners, status and resolutions for approvals, waivers, disputes and exceptions. Block unauthorized self-approval and privilege escalation.

## Device-Independent Approvals

Principals and trustees must not be required to use desktop computers to approve routine school operations.

Release 1 shall provide responsive approval screens usable from supported mobile browsers, tablets and desktops.

All devices use the same server-side authorization and approval records.

A request approved on one device must not remain independently actionable on another device.

Approval links or notifications must not bypass authentication.

Sensitive student and financial details should not be unnecessarily exposed in external notification previews.

Native Android/iOS push-notification implementation is deferred with the native mobile applications.

## Execution Reliability

Automated operations must be designed for reliable execution.

Required principles include:

- Durable execution state
- Idempotent processing where applicable
- Retry policies
- Duplicate prevention
- Error classification
- Failure visibility
- Exception escalation
- Auditability

A repeated payment-confirmation event must not generate a second receipt or duplicate financial allocation.

A repeated admission-confirmation event must not create an additional student enrollment or duplicate school identifiers.

Failed notification delivery must not silently disappear.

Implementation technology will be determined during technical design.

Bound retries with backoff and surface unrecoverable jobs to an owner. Workers validate tenant and school scope and service permissions, independently of the UI. Use school-local calendars, time zones and effective dates. Avoid sensitive personal data in operational logs.

## Financial Automation Safeguards

Financial outcomes must be calculated using deterministic, validated business rules.

AI-generated suggestions must not become the authoritative source of financial charges or settlement calculations.

Rules governing concessions, late fees, allocation, refunds and receipts must be versioned and auditable.

Partial payments must not be interpreted as implicit fee concessions.

Approval authority is evaluated before applying sensitive financial adjustments.

Original financial transactions are preserved when corrections or reversals occur.

No payment is treated as confirmed merely because an external message or screenshot claims success.

## Canonical reference example — APPROVED AS CAPABILITY, PARAMETERS ILLUSTRATIVE
**Fee penalty:** installment due 10 December; late fee ₹3 per day beginning 11 December, configured by an authorized administrator with scope and effective dates. The amount/dates are illustrative examples, not universal defaults.

A usable policy template must eventually cover: amount, currency, overdue start, per-day/one-time/weekly frequency, grace days, caps, school/fee-head applicability, partial payments, calendar day/holiday policy, waiver/refund/adjustment authority, prospective versus retrospective changes, notification and escalation settings. Exact calendar handling, precedence and calculation edge cases remain open for technical design. The supported configuration capabilities are approved.

## Reminders and Notifications

Authorized administrators configure reminder schedules, recipients, channels and templates.

Supported examples include:

- Upcoming admission examination
- Incomplete admission documents
- Admission decision required
- Fee due soon
- Fee due today
- Overdue fee
- Pending approval
- Scheduled report availability

Reminders shall respect current record status, applicable school policies and recipient permissions.

Fee reminders must use the latest confirmed outstanding balance.

Approved payments, waivers, disputes or other relevant events may stop or adjust future reminders.

Communication delivery failures are recorded and handled according to the configured retry and escalation policy.

Apply contact preferences and applicable consent, recipient deduplication and rate limits. Support English, Gujarati and Hindi templates. Activate external channels only after F04 verification and approval.

## Scheduled Reports

Authorized users may schedule permitted reports by frequency, type, school scope and recipient.

Reports must be generated from authorized, consistent data.

Delivery must not expose one school's information to unauthorized users.

Generation results, delivery attempts and failures shall be recorded.

Secure access links may be used where appropriate instead of distributing sensitive attachments unnecessarily.

Recheck recipient authorization at delivery and whenever a protected report link is opened.

## Audit and Exception Handling

Significant business decisions and automation effects must be traceable.

The system shall preserve:

- Actor or service identity
- Action
- Affected record
- Organization and school context
- Date and time
- Original and changed values where appropriate
- Approval or override reason
- Relevant policy version
- Execution outcome

Authorized exceptions must permit legitimate operations to proceed without concealing their exceptional nature.

Exceptions do not authorize violations of mandatory legal or security requirements.

## Checkpoint 004 — Approved Technical Execution Architecture

**Status:** Decisions **004-D-01 through 004-D-04**, supported by 004-B, 004-C and 004-E, are approved architectural direction. This section does **not** authorize implementing workers, database tables, payment interfaces or production integrations.

### Structured policy model and precedence (004-D-01, 004-D-04)

- Provide typed, validated policy templates scoped to the appropriate tenant, school, academic year and effective dates; record the approved published version used by each consequential evaluation.
- Evaluate **applicable mandatory regulatory/security controls first**. A valid school-specific policy may override broader approved defaults only within supported permissions and explicit priority/conflict rules.
- Where multiple policies match, apply a deterministic documented precedence mechanism, not “most recently edited wins.” Exact inheritance and conflict cases remain for technical specification.
- Keep student-facing business configuration self-service while prohibiting arbitrary executable scripts in school policies.

### Shared approvals, permission checks and audit (004-B-01, 004-B-02, 004-B-04, 004-D-02)

- Use **one central approval state machine and Operations Inbox** for Admissions, Student Management and Fees, recording requester, affected school/tenant, proposed action, approver authority, decision, remarks, applied policy version and event history.
- Verify scoped authorization and separation of duties **at decision time** and again when executing the approved action. Prevent replay and simultaneous duplicate decisions across devices.
- Write append-only, privacy-minimized audit events for relevant actions, worker effects, policy publications and exceptions; distinguish service actors from human actors.

### Durable MariaDB-based execution (004-D-03)

- The initial approved mechanism is **MariaDB-backed persistent events/jobs with a Python worker and scheduler**. Persist scheduling, ownership, attempts, completion/failure and sufficient idempotency context for safe retry.
- Workers must revalidate tenant/school scope, applicable policy versions and relevant business state; they must not rely on permissions supplied by an untrusted client or stale UI.
- Protect admission confirmation, GR/receipt allocation, payment posting and fee adjustments against duplicate execution under retry and concurrency. Failed jobs surface for authorized resolution.
- Exact locking, transaction/outbox strategy, polling/queue package, backoff, dead-letter handling and worker deployment are **OPEN for technical design**, not approved implementation details.

### Financial events and external effects (004-C-01 through 004-C-04, 004-E-01, 004-E-02)

- Only verified payment events may produce payment allocations and receipts. Keep payment records and allocations distinct; the fee ledger and its reconciled projections determine balances.
- Preserve original assessed obligations and the version of each fee policy that was applied; corrections use traceable adjustments, reversals and verified refunds.
- Consume or expose automation-triggering operations through authorized, versioned FastAPI REST interfaces and documented OpenAPI contracts.
- Reports, documents and notification links require authorized access; database metadata does not make separately stored private file contents publicly accessible.

**Implementation boundary:** No code, migrations, providers, infrastructure changes or Git writes are authorized by these approved decisions. The detailed event, policy, approval and API contracts are to be designed and reviewed before implementation.

## Automation implementation details — OPEN FOR TECHNICAL DESIGN
The **MariaDB-backed durable jobs/events plus Python worker and scheduler** model is now approved by 004-D-03, as are structured policy templates under 004-D-01. Select and validate the specific implementation libraries, job locking/claiming, failure handling, monitoring and deployment design in the next technical specification. More elaborate orchestration and AI-assisted rule drafting are not part of the approved MVP. Do not create schema or code without separate authorization.

## AI boundary — APPROVED PRINCIPLE
AI may **propose or explain** policies, summarize exceptions, draft notifications and assist search. Deterministic, testable code must calculate monetary obligations, enforce permissions and execute financial state transitions. Consequential AI-assisted changes require validation and appropriate human authorization.

## Regulatory rules — APPROVED PRINCIPLE
Represent board/region/school-type applicability, effective dates and scope; do not apply a new regulation globally merely because it is national or Gujarat-related. New software capability releases are vendor-controlled and shared; individual applicability follows legal scope and configured institutional context.

## Not approved for MVP
General-purpose drag-and-drop workflow builder, arbitrary dynamic scripts, unconditional autonomous high-stakes approvals, blanket AI financial decision-making, and broad ERP module expansion.

See the [product scope](PRODUCT-SCOPE.md) for business workflows and the [roadmap](IMPLEMENTATION-ROADMAP.md#pilot-qualification) for qualification.

---

## Checkpoint 004-F — Approval and automation execution clarifications

**Approved:** 004-D-03 establishes durable MariaDB-backed events/jobs, a Python worker/scheduler, retries and idempotency. The exact lock/lease algorithm, deployment topology, queue library and backoff policy are **OPEN**, not a re-opening of the approved architecture.

**Approved 004-F-06:** Sensitive decisions escalate to an authorized Trustee/Super Admin. Action-specific fallback must be separately approved; no blanket self-approval. Each approval stores or references an immutable proposal (original value, requested value, subject version, reason and governing policy version). On continuation, revalidate current subject state; if changed, route to review rather than applying a stale proposal.

**Approved 004-F-02:** Exceptional AMANEX support actions require scoped, expiring, justified, revocable, customer-visible access grants and audit. Ordinary platform provisioning must not entail routine school-data visibility.

**Design gap, not a new approved table:** The Operations Inbox must accommodate non-approval work (failed jobs, duplicates, missing information) as well as approval requests. A `work_item` or equivalent is a candidate design, not yet authorized physical DDL. Leased jobs require owner/fencing controls; outcomes must be retry-safe and tenant-checked.

**Future policy editor gate:** typed validated fields, versioned policy preview, clear override/precedence rules and explicit pause/resume behavior. Prefer simple understandable school policy editing, but no replacement/merge algorithm is approved merely by this note.
