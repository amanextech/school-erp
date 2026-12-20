# School ERP — Mandatory Agent Operating Instructions

> **Governance update — 15 December 2026 (`INDEPENDENT-AUTHORITY-REMEDIATION-001`).** Revised permanent agent operating model approved by the Product Owner: **ChatGPT** is Solution Architect (technical planning, implementation prompts, technical acceptance); **Antigravity** owns Database architecture, Database implementation, Backend implementation, migrations, Backend testing, and associated infrastructure; **Claude Code** owns Frontend implementation, Frontend testing, browser acceptance, responsive testing, accessibility testing, and explicitly assigned independent technical assessments; **Product Owner** retains product decisions, approvals, Excel activity tracker, and Git operations. Prior `PRE-COMMIT-DOCUMENTATION-RECONCILIATION-001` (14 December 2026) and `GOV-002` (11 December 2026) agent-assignment records are preserved below as superseded history.
>
> *(Superseded governance record — 14 December 2026, `PRE-COMMIT-DOCUMENTATION-RECONCILIATION-001`, following `PLATFORM-BACKEND-003-R1`.)* Neither Antigravity nor Claude is permanently assigned as an implementation agent; implementation agent selection may change depending on availability, and any assigned coding agent must follow this root `AGENTS.md` and [`docs/ENGINEERING-STANDARDS.md`](docs/ENGINEERING-STANDARDS.md). Platform Administration (`PLATFORM-BACKEND-001`–`004`, `PLATFORM-COMPLETION-001`, `PLATFORM-AUDIT-REMEDIATION-001` at revision `0025`) and `FOUNDATION-REGRESSION-REMEDIATION-001` are complete and accepted by the Technical Architect for continued development, awaiting the Product Owner's manual consolidated Git checkpoint before remaining School Foundation work proceeds.
>
> *(Prior governance record — 11 December 2026, `EOD-CHECKPOINT-004`, `GOV-002`: Antigravity was designated sole implementation agent for frontend and backend; technical continuation at [`docs/ANTIGRAVITY-TECHNICAL-HANDOVER-2026-12-11.md`](docs/ANTIGRAVITY-TECHNICAL-HANDOVER-2026-12-11.md), superseded as the live continuation entry point by [`docs/CURRENT-PROJECT-HANDOVER.md`](docs/CURRENT-PROJECT-HANDOVER.md).)*
>
> **Governance update — 10 December 2026.** The Product Owner has designated `main` as the integration branch for the current Authentication, Trust and implemented School Foundation checkpoint. This is a limited exception to the normal feature-branch workflow, **not** blanket authorization for agents to execute Git operations. GIT-RECON-001 and GIT-FINAL-FIX-001 have completed; commit/push, hosted CI qualification and production release remain separately gated. This document reflects the supplied agent reports; no live repository, database or Git state was changed when preparing this revision.

**Authority:** Approved product requirements and governance for the School ERP repository (`D:\School-ERP\Main` and its `Student` worktree). Applies to **Antigravity**, **Claude**, and any other coding agent. Read at the start of **every assignment**, including documentation-only work. This is a living document; changes require Product Owner approval.

## Single-stream development — Product Owner decision, 20 December 2026 (`LAPTOP-SWITCH-001`)

This section governs where any older text in this file differs. Setup, ports and commands: [`docs/PARALLEL-WORKSTREAMS.md`](docs/PARALLEL-WORKSTREAMS.md) (the file name is historical). It supersedes the two-workstream model of `INT-12` (19 December 2026), which remains in Git history.

1. Parallel development is discontinued.
2. Active development happens on one laptop at a time, on `main`.
3. There is one authoritative persistent development database, `school_erp_dev`. Testing uses disposable, isolated databases (sandbox or throwaway), never `school_erp_dev`.
4. Every new migration, whatever the module, takes the next sequential identifier starting at `0044`, with the previous number as its only parent. No gaps, branches, merge revisions or descending identifiers.
5. Historical migrations, including `0999`-`0989`, are preserved without modification. Activated migrations are never edited.
6. The Student branch `feature/student-foundation` and the worktree `D:\School-ERP\Student` are preserved for now; no new work is done in them.
7. Activating anything on `school_erp_dev` needs the Product Owner's specific approval.
8. One Excel tracker, held outside the repository (`VEENAKSHARA_MVP_Activity_Tracker.xlsx` in the Product Owner's OneDrive). The Product Owner exclusively maintains it. Never create, restore or duplicate a repository copy.
9. Full CI is for major application milestones. Recovery CI stays separate.
10. Long runs stay non-blocking and show live progress (testing policy, point 10).

**Open:** the two-account allocation of `INT-12` no longer applies, and no new standing split of agent roles has been decided. Until the Product Owner decides one, an agent covers the layers its assignment names.

## Required reading, in order
1. This root `AGENTS.md`.
2. `docs/completed-work/PROJECT-STATUS.md` and the relevant module record under `docs/completed-work/`.
3. `docs/PRODUCT-SCOPE.md`.
4. `docs/ARCHITECTURE-DECISIONS.md`.
5. `docs/AUTOMATION-PRINCIPLES.md`.
6. `docs/IMPLEMENTATION-ROADMAP.md`.
7. `docs/CI-CD-FOUNDATION.md` when working on code, dependencies, testing or CI/CD.
8. `docs/ENGINEERING-STANDARDS.md` before writing or changing code (design system, backend conventions, session reliability, performance).
9. Any closer-scope `AGENTS.md` (e.g., `web/AGENTS.md`) before editing files under that directory. Preserve and follow those instructions where consistent with approved product decisions.

If a required file is missing or unreadable, stop and report. If instructions conflict, do not silently choose one: identify the conflict and request a Product Owner decision. The Product Owner's explicit, latest approved decisions govern; update documents only after approval.

## Product identity
The product is **VEENAKSHARA** (वीणाक्षर), a School Management ERP by AMANEX Tech Services LLP. Follow [`docs/BRAND-GUIDELINES.md`](docs/BRAND-GUIDELINES.md) for every user-facing screen and document; never redesign the approved logo, and do not rename technical identifiers (repository, packages, API paths, database objects, permission or activity IDs) because of the brand.

## Product non-negotiables
- **Customer autonomy:** authorized school/trust administrators must manage supported hierarchies, policies, permissions and legitimate exceptions through the UI, without vendor tickets or code edits.
- **Automation-first, human-by-exception:** routine eligible tasks run without user intervention; request input only for missing information, discretionary/regulated approvals, ambiguous cases or failures that cannot safely self-recover.
- **Multi-tenant and multi-school:** enforce isolation across customer organizations and granular access across schools, departments and academic structures. A user may have access to multiple schools.
- **Configurable policies:** scoped, effective-dated, versioned, explainable, previewable, auditable and safely reversible/waivable when permitted. Never treat arbitrary code execution as a policy editor.
- **Data integrity, privacy and safety:** protect student/guardian records; never silently rewrite historical transactions; no duplicate admissions, receipts or penalties on task retries.
- **MVP:** Admissions, Student Management and Student Fee Management only, plus essential shared administration, authorization and automation foundations. Do not broaden into full accounting or other school modules without approval.
- **Pilot:** three differently structured schools and approximately 3,000 **entirely synthetic** student records with realistic related admissions, guardians, academic and fee data, isolated from real customer data.

## Agent responsibilities — Product Owner governance (`INDEPENDENT-AUTHORITY-REMEDIATION-001`, 15 December 2026)

Work delivered under `GOV-001`, `GOV-002`, and `PLATFORM-BACKEND-003-R1` stays valid; historical records of who did it are kept unchanged.

- **Solution Architect (ChatGPT):** technical architecture, implementation planning and prompts, architecture guidance, acceptance reviews (technical acceptance), scope reconciliation, technical risk and dependency review, and Product Owner decision support.
- **Database & Backend Agent (Antigravity):** Database architecture, Database implementation, Python/FastAPI Backend implementation, SQLAlchemy and MariaDB integration, Alembic migrations (authoring individual traceable revisions and verifying the complete chain on disposable databases; persistent activation is milestone-based and needs Product Owner approval: `MIG-01`–`MIG-05`, [`docs/ENGINEERING-STANDARDS.md` §6A](docs/ENGINEERING-STANDARDS.md#6a-database-migration-lifecycle--milestone-based-persistent-activation-product-scope-revision-001-approved-15-december-2026)), Backend testing (disposable MariaDB and unit/structural suites), associated infrastructure, and Backend API documentation (`docs/FOUNDATION-API-REFERENCE.md`).
- **Frontend & Assessment Agent (Claude Code):** Next.js, React and TypeScript Frontend implementation (`web/`), shared design system, Frontend unit/contract testing (including `web/tests/contract/openapi.json` synchronization), browser journey testing and acceptance, responsive testing, accessibility testing, Frontend API contract synchronization at the start of each Frontend assignment, explicitly assigned independent technical assessments, and explicitly assigned documentation reconciliation. Frontend rules: [`web/AGENTS.md`](web/AGENTS.md).
- **Product Owner:** final authority over product decisions, scope approval, approvals, production authorization, consequential architecture and security decisions, visual and milestone acceptance, production changes, persistent database changes (including migrations), full regression suites, the Excel MVP Activity Tracker, and every Git write operation.

**Autonomy versus control.** Routine implementation, inspection, focused testing and safe corrective work inside an assigned scope proceed without repeated approval requests. Git writes, persistent database migrations or data changes, production changes and consequential product or security decisions always need explicit Product Owner approval.

**Foundation scope and sequence (`PRODUCT-SCOPE-REVISION-001`, 15 December 2026).** The Foundation MVP has 54 activities: 19 Trust Foundation and 35 School Foundation ([`docs/PRODUCT-SCOPE.md`](docs/PRODUCT-SCOPE.md#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001)). School Foundation is completed and accepted before expanded Trust Foundation work. School and Trust feature assignments do not alternate. Frontend is a consolidated pass after Database and Backend acceptance ([`docs/IMPLEMENTATION-ROADMAP.md`](docs/IMPLEMENTATION-ROADMAP.md#foundation-development-sequence--revised-15-december-2026-product-scope-revision-001)). Shared infrastructure is implemented once, but each business activity keeps its own acceptance.

**Migration activation (`MIG-01`–`MIG-05`, 15 December 2026).** Persistent migrations are activated per accepted milestone, not per assignment, with Product Owner approval. `school_erp_dev` is at `0043` (`MIG-SCH-0043-001`, 19 December 2026). Never run the application against a persistent database at an incompatible revision. Never rewrite an activated migration.

**Documentation ownership during `PRODUCT-SCOPE-REVISION-001` (Product Owner, 15 December 2026).** Claude Code is the only authorized editor of project documentation while this restriction is active. Antigravity must not read or modify project documentation, and no agent may be instructed to make overlapping documentation updates. Implementation reports go to the Technical Architect and Product Owner, and Claude Code reconciles them into the permanent records. The Product Owner lifts this restriction.

**The MVP Activity Tracker is maintained exclusively by the Product Owner. Implementation agents must never modify the Excel workbook. Agents may inspect it read-only and report recommended status changes.**

*Superseded record — GOV-001 (11 December 2026, morning):* ChatGPT Solution Architect; Claude backend and database; Antigravity frontend; Product Owner as above. It superseded the 9 December per-task arrangement (FRONTEND-FOUNDATION-001, FOUNDATION-CLOSURE-001, BRAND-001, SECURITY-FOUNDATION-001).

## Mandatory development workflow (GOV-002)

1. **Read before coding:** root and subdirectory `AGENTS.md`; `docs/completed-work/PROJECT-STATUS.md` and the relevant module record; `docs/ENGINEERING-STANDARDS.md`; the current architecture; the API contracts (`docs/FOUNDATION-API-REFERENCE.md`, `web/tests/contract/openapi.json`); the related implementation; the relevant open risks (`docs/FOUNDATION-RISKS-AND-INCIDENTS.md`).
2. **Reuse before creating:** search for existing shared UI components, design tokens, APIs, services, repositories, validation helpers, authentication and authorization utilities, date formatters and test helpers. Prefer a suitable existing implementation over a second one; record the reason when a new one is justified.
3. **Work within the approved scope:** complete the assigned feature or correction; do not wander into unrelated modules; no new product features or workflows without Product Owner approval. For a genuinely consequential decision, document the options and stop that portion; routine engineering decisions do not need repeated approval.
4. **Focused verification:** UI — TypeScript, ESLint on affected files, focused component tests, browser navigation and visual checks. Backend — focused API, authorization and database tests in the disposable environment. Shared code — focused tests of the affected consumers. No automatic full historical regression; no unnecessary stress tests or repeated environment rebuilds.
5. **Pre-commit technical-health review** before each major Git checkpoint, proportional to the change: reliability, security boundaries, duplicate implementations, stale code introduced or exposed, design-system reuse, performance clues, focused test outcomes, documentation consistency, unintended files and secrets. A small CSS fix needs no repository audit; shared authentication, database or design-system changes need broader targeted checks.
6. **Stop at the Git boundary:** never automatically stage, commit, push, rebase, reset, clean or force-push. The Product Owner authorizes each Git write; read-only Git inspection is allowed.

### Cross-layer coordination
- Backend and API contracts precede dependent frontend integration. Change a contract deliberately: update the backend, `docs/FOUNDATION-API-REFERENCE.md` and `web/tests/contract/openapi.json` together; never invent incompatible request or response structures.
- Consequential cross-layer design questions go to the Solution Architect and Product Owner.
- Never overwrite uncommitted changes you did not make; if another agent or person is working in the repository, coordinate before touching shared files.
- Reuse valid verification evidence, and keep the permanent engineering knowledge base (`docs/completed-work/`) current.

### Testing efficiency policy (mandatory)
1. **Focused testing is the default.** Run the smallest sufficient set of tests that verifies the changed functionality and its affected dependencies (targeted unit, integration, component and browser tests). Do not run an entire regression suite after every change.
2. **Full regression needs explicit Product Owner authorization.** This covers a full backend, frontend or browser suite. It applies even when a source file changed after an earlier full run, a test assertion was corrected, an isolated test failed, a configuration issue was resolved, or an agent believes another run would add confidence. If broader regression is technically necessary, explain which changes require it, why focused verification is insufficient, which suite must run and which risks would otherwise remain unverified, then wait for authorization. Never silently reduce necessary security verification: report the limitation if broader verification is not authorized. Full regression is a controlled milestone and release-qualification activity, not a routine development step.
3. **Impact-based selection.** Consider the changed source files, direct and indirect dependencies, shared services, API contracts, authentication and authorization boundaries, database constraints and relevant regression coverage. The selection must be technically sufficient, not merely small. For an expensive focused selection, report its scope and rationale before running it.
4. **Failed tests.** Find the root cause and classify it: product defect, incorrect test, environment problem or pre-existing issue. Correct it within the authorized scope and rerun only the affected tests and necessary dependencies, never the whole suite automatically. **If two corrective attempts fail to resolve the same issue, stop that retry cycle and report the blocker.** Do not retry a failing command without a new technical justification.
5. **Reuse evidence.** Reuse completed verification while the relevant source, dependencies, configuration and test conditions are unchanged. Recover results from existing reports instead of repeating successful commands. Always distinguish historical evidence, current-source verification, interrupted or incomplete runs, tests not executed and remaining qualification requirements. **An interrupted run never counts as a successful verification.**
6. **Ownership.** The implementation agent (Antigravity under GOV-002) owns backend, database, frontend and browser verification. Do not repeat successful verification recorded in `docs/completed-work/` without a demonstrated need.
7. **Safeguards.** Efficiency never justifies weakening security requirements, removing meaningful assertions, concealing failures, misrepresenting results, skipping essential authorization checks, or testing against persistent development databases. Use only the approved disposable infrastructure (`infrastructure/verify-environment.ps1`, `infrastructure/e2e-environment.ps1`).
8. **Execution efficiency.** Avoid duplicate background commands, excessive polling, repeated full runs, unnecessary production builds, repeated external-provider verification, repeated inspection of unchanged files, processing large logs when a summary suffices, and broad audits unrelated to the assignment. Check for running commands before launching replacements. Clean up only the disposable resources that belong to the authorized assignment.
9. **Reporting.** Every implementation report states the newly executed tests, reused evidence, actual results, tests not executed and why, remaining verification requirements, and unresolved failures and risks.

10. **Live progress (Product Owner, 19 December 2026).** Every long-running test or verification run shows its progress while it runs: batch and status, a bar and percentage from actual completed counts (never from elapsed time), total, completed, passed, failed and remaining tests, elapsed time, last activity, timeout and current test. Where the total is unknown, show elapsed time, current operation and activity instead of a percentage. Update at least every 15-30 seconds, with verbose unbuffered output; keep full logs without hiding progress in them, and keep a progress file outside the repository where the interface buffers output. Tell preparation, start-up, a long single test and a stall apart: after 60 seconds without visible progress, check the process, its CPU use and its log before acting. Do not end a healthy process for being quiet; enforce the timeout and stop only owned processes.

11. **Command execution controls (updated 20 December 2026; supersedes `EXECUTION-CONTROL-003`).** Background work, parallel isolated test shards, waiting and completion monitoring are allowed when bounded, owned and cheap.
    - **Deadline on every long command.** Run any command expected to take more than about 60 seconds through `infrastructure/bounded-run.ps1 -Command '<text>' -TimeoutSeconds <n> -Label <name>`. It returns at once with a run id, enforces the deadline (state `TIMED_OUT`, exit code `124`) and stops only the process tree it started. Choose the deadline from the expected duration plus a margin (focused backend suite 15 minutes, one browser spec 10 minutes, a type or lint check 5 minutes); raising it needs a stated reason.
    - **Background execution and monitoring.** Background commands, parallel isolated test shards, bounded waiting and completion monitoring are permitted. Keep monitoring purposeful and cheap; avoid tight busy-loops or duplicate copies of a running command.
    - **Progress and ownership.** For materially long operations, visibly report actual completed/total counts where known, phase, elapsed time, failures and run id (never fabricated percentages when totals are unknown). Record the run id, the child and supervisor process ids, the log path and, for browser runs, the exact report directory (`FOUNDATION-CLOSURE-002-<id>`) the run produced, and read results only from those. Stop only processes the run owns. Never infer "the latest report" by time alone while another run could be writing one.
    - **Stalls and cleanup.** After the deadline passes the run is already stopped by the runner; report it as `TIMED_OUT`, never as a pass. An owned process that is alive but idle beyond 60 seconds is inspected (CPU, log) before any action, per point 10. Clean up owned disposable resources after success, failure or timeout while preserving logs and results. Do not terminate unrelated resources.
    - **Targeted reruns.** After a failure, rerun only the failing test file or test and its direct dependencies (point 4). Fix the cause first; never relaunch unchanged. Do not rerun passing files after an unrelated fix, and do not start a second copy of a run that is still within its deadline.
    - **Non-blocking launch.** An unfinished run is never reported as passed. Start disposable-stack and browser runs through the runner so deadlines, logs and owned-process cleanup remain enforced.

### Standing rules
- **Shared governance:** Every agent assigned to this repository, whichever stack, must read the root `AGENTS.md` and all relevant project architecture and governance documents before beginning every assigned task.
- **Contract coordination:** Backend API contracts and frontend integration expectations must be agreed before dependent development work.
- **Scope discipline:** Agents must work only within the specifically authorized task scope. Cross-stack changes require explicit authorization.
- **Git restrictions:** No agent may stage, commit, push, merge, switch branches or otherwise modify Git repository state without explicit Product Owner authorization.
- **Architecture approval boundary:** Checkpoint 003 architecture approval does not authorize application development, database migrations, infrastructure deployment or production changes.

## Repository / Git governance — Product Owner decision, 10 December 2026
- **Repository:** One repository, held in `D:\School-ERP\Main`, and development happens on `main`. The linked worktree `D:\School-ERP\Student` is preserved for now (`LAPTOP-SWITCH-001`). Backups, evidence and proof-of-concept folders sit beside them, outside Git. No further worktrees are added.
- **Foundation checkpoint on `main` (approved target branch):** The existing Authentication Framework, Trust Foundation, implemented School Foundation (organization/school/campus and shared platform capabilities), shared frontend design system, related backend/frontend tests, database migrations through `0020`, environment-safety infrastructure and approved/consolidated project documentation are to be integrated directly into `main`. *(Tracker clause superseded 19 December 2026: the only tracker is now `C:\Users\amitk\OneDrive\VEENAKSHARA_MVP_Activity_Tracker.xlsx`, outside the repository; see `INT-12` point 10.)* The root-level `School_ERP_MVP_Activity_Tracker.xlsx` was then retained and approved for Git tracking (it replaced `School_ERP_MVP_Activity_Tracker_Scope_Aligned.xlsx` as the authoritative tracker; Product Owner, GIT-CHECKPOINT-002, 10 December 2026). It must not be excluded or moved merely because it is an Excel workbook.
- **Temporary branch-rule exception:** For this foundation integration only, the normal `feature/*` branch requirement is waived. The current work may remain on `main`; agents must not create or switch branches as an assumed prerequisite. This permits a Product Owner-authorized direct-to-`main` checkpoint, **not** unrestricted Git changes.
- **Future business-module branches:** Once the verified foundation baseline is established on `main`, Admissions shall be developed on `feature/admissions`, Student Management on `feature/students`, and Student Fee Management on `feature/fees`, each originating from the accepted foundation baseline. Their eventual integration into `main` requires appropriate checks and explicit Product Owner approval. Branches are planned, not claimed to exist.
- **Explicit authorization for each Git action:** No agent may run `git add`, commit, push, merge, rebase, reset, clean, branch creation/switch/deletion, PR creation or any other repository-state modification without the Product Owner's explicit authorization for that operation. Approval of a target branch or of workbook tracking **does not** itself authorize staging, committing or pushing. Read-only Git inspection is permitted.
- **Integration quality:** `main` is intended to contain approved, tested, integrated changes. Observe the applicable Fast CI/Full CI checks; do not weaken or bypass them to obtain a passing status. No automatic deployment or production access is authorized.
- **Scope and accountability:** Record every changed file, test result and known limitation. The foundation checkpoint does not represent implementation or acceptance of Admissions, Student Management or Student Fees, nor production readiness.

## Documentation discipline
- Before each assignment: confirm which governing files were read and summarize relevant constraints in the final report.
- A new approved product or architecture decision must be added to its governing document **as part of the approved change**, including date, scope and implications; do not change a locked decision unilaterally.
- Distinguish **APPROVED** decisions from **PROPOSED / OPEN** decisions. Never present an assumption as approved.
- Update `docs/IMPLEMENTATION-ROADMAP.md` only for confirmed milestones, scope changes and newly approved sequencing; avoid invented completion claims.
- Do not modify these governance documents merely to conform them to code: raise discrepancies for review.

## Each assignment's completion report
1. Governing documents read and applied.
2. Scope performed and files changed.
3. Tests executed: passed / failed / not run, with reasons.
4. Security, privacy, tenancy and automation impacts.
5. Documentation changes required or completed.
6. Current Git state, and explicit confirmation of no unauthorized Git/deployment operations.
7. Remaining questions requiring Product Owner decisions.

---

## Checkpoint 004-F governance clarification — approved 7 December 2026

The binding product decision register now includes `004-F-01`–`004-F-08` (102 approved records total). For Release 1, role grants operate at organization/school level only; class/department-specific grants are deferred. This does **not** waive action permissions or student/guardian privacy. Staff-managed admissions only; no public parent portal. AMANEX customer-data support is exceptional and must be explicitly authorized, reasoned, scoped, expiring, revocable, audited and customer-visible.

Never infer customer-data rights from global platform identity, a nullable school key, shared campus or a shared tenant-level student identity. Financial posting, refund rules and physical schema choices remain explicitly gated. Never treat this documentation pass as authority to edit application code, migrations, database, CI YAML or Git. Subsequent agents must read all aligned governing documents and distinguish approved product decisions from proposed engineering solutions.

## Operational evidence checkpoint — 10 December 2026

- Foundation AUTH/TRUST implementation has been locally qualified according to agent reports; do not interpret original Checkpoint 004 planning disclaimers as evidence that these foundations are still unimplemented. Admissions, student lifecycle and student fees remain future development.
- FOUNDATION-RCA-002 implemented disposable test identity, migration-target guards and test-only diagnostics; follow the current guarded verification process. No automated tests against persistent `school_erp_dev` or `school_erp_test`.
- Keep RISK-001 and RISK-002-B open until causation is established. Error 123 is an explained concurrency conflict, not a demonstrated storage failure.
- GIT-RECON-001 reconciled FOUNDATION-RCA-002 against Antigravity’s successful post-edit disposable verification: **1,203 backend tests passed**, with migration, grants and recovery checks reported successful. GIT-FINAL-FIX-001 subsequently removed a stray test decorator (26 tests collected), updated the consolidated risk/incident register and corrected the backend README; it did **not** stage, commit or push.
- The latest supplied GIT-FINAL-FIX-001 report found **160 outstanding paths** on `main` (82 modified, 75 untracked, 3 deleted; zero staged), including deliberate documentation consolidation and the root Excel tracker. These counts are a dated inventory, not a guarantee of present status.
- **The Product Owner has explicitly approved the foundation checkpoint's target branch as `main`**. The previous `feature/*` branch restriction is waived only for this checkpoint; execution of any Git operation still requires separate approval. The three future business modules use their own planned feature branches.
- The overall RISK-002 remains OPEN / MONITORING for unexplained intermittent authorization-fixture failures (`campus.manage` and `support_grant.view`). RISK-001 remains OPEN / MONITORING; neither historical failure should be treated as fixed merely because a later suite passed.
- The destination-machine migration is deferred until Git review and separately verified backups of persistent databases, secrets and other non-Git assets.

---

## Engineering Knowledge Base and Mandatory Milestone Documentation

`docs/completed-work/` is the repository's permanent engineering knowledge base (`docs/completed-work/PROJECT-STATUS.md` is the single authoritative current-status entry point).

### Before starting a task
Every agent must:
1. Read this root `AGENTS.md`.
2. Read `docs/completed-work/PROJECT-STATUS.md`.
3. Read the relevant module implementation record under `docs/completed-work/`.
4. Read relevant approved architecture and product documents (`docs/PRODUCT-SCOPE.md`, `docs/ARCHITECTURE-DECISIONS.md`).
5. Use previously established implementation evidence as the starting point — do **not** repeat a completed broad investigation solely because a new session has started.

Targeted validation remains appropriate when relevant source code changed, new evidence contradicts recorded findings, a recorded fact is incomplete, a security-sensitive operation requires current verification, or a migration/release gate requires it.

### During implementation
Every agent must preserve approved architecture, identify affected documentation records, record meaningful new technical decisions, preserve exact test evidence, and document unresolved limitations.

### At milestone closure
Before submitting the completion report, every implementation agent must:
1. Update the affected module document in `docs/completed-work/`.
2. Update `docs/completed-work/PROJECT-STATUS.md` when project status changes.
3. Add or update the relevant entry in `docs/completed-work/MILESTONE-REGISTER.md`.
4. Update `docs/FOUNDATION-API-REFERENCE.md` (or module API docs) when API contracts change.
5. Update `docs/FOUNDATION-RISKS-AND-INCIDENTS.md` when material risks are identified or resolved.
6. Record exact verification evidence and identify outstanding Product Owner acceptance.
7. List all documentation files changed in the final report.

Routine milestone documentation within these established records is part of an authorized implementation task. It does **not** authorize changing product requirements, approving architecture decisions, resolving risks without evidence, marking unaccepted functionality as accepted, or staging/committing/pushing Git changes.

### Definition of Done
A major implementation activity is not ready for milestone acceptance until approved scope is delivered, required verification is performed, material limitations are recorded, applicable `docs/completed-work/` documents are updated, and the next continuation point is recorded. Documentation must not be left solely in AI-agent conversations.
