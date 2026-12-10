# School ERP — Mandatory Agent Operating Instructions

> **Governance update — 10 December 2026.** The Product Owner has designated `main` as the integration branch for the current Authentication, Trust and implemented School Foundation checkpoint. This is a limited exception to the normal feature-branch workflow, **not** blanket authorization for agents to execute Git operations. GIT-RECON-001 and GIT-FINAL-FIX-001 have completed; commit/push, hosted CI qualification and production release remain separately gated. This document reflects the supplied agent reports; no live repository, database or Git state was changed when preparing this revision.

**Authority:** Approved product requirements and governance for the `D:\School-ERP` repository. Applies to **Antigravity**, **Claude**, and any other coding agent. Read at the start of **every assignment**, including documentation-only work. This is a living document; changes require Product Owner approval.

## Required reading, in order
1. This root `AGENTS.md`.
2. `docs/completed-work/PROJECT-STATUS.md` and the relevant module record under `docs/completed-work/`.
3. `docs/PRODUCT-SCOPE.md`.
4. `docs/ARCHITECTURE-DECISIONS.md`.
5. `docs/AUTOMATION-PRINCIPLES.md`.
6. `docs/IMPLEMENTATION-ROADMAP.md`.
7. `docs/CI-CD-FOUNDATION.md` when working on code, dependencies, testing or CI/CD.
8. Any closer-scope `AGENTS.md` (e.g., `web/AGENTS.md`) before editing files under that directory. Preserve and follow those instructions where consistent with approved product decisions.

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

## Authorized agent roles (current operating arrangement, updated 9 December 2026)

Roles are assigned **per task** by the Product Owner. The list below records who holds which assignment now; it is **not a permanent allocation** and does not restrict which agent the Product Owner may assign to any area in future.

- **Claude (Claude Code / Claude Desktop):** assigned Python/FastAPI backend development, MariaDB integration, database migrations, backend services, API development, backend tests and PDF/document generation, and — by explicit task assignment (FRONTEND-FOUNDATION-001, FOUNDATION-CLOSURE-001) — the Next.js frontend foundation work and its verification.
- **Antigravity:** previously assigned the Next.js/React/TypeScript frontend and its tests (including the Cloudflare PQC proof of concept); may be assigned frontend or other work again. Future mobile frontend development may be assigned after separate authorization.
- **Shared governance:** Every agent assigned to this repository, whichever stack, must read the root `AGENTS.md` and all relevant project architecture and governance documents before beginning every assigned task.
- **Contract coordination:** Backend API contracts and frontend integration expectations must be agreed before dependent development work.
- **Scope discipline:** Agents must work only within the specifically authorized task scope. Cross-stack changes require explicit authorization.
- **Git restrictions:** Neither agent may stage, commit, push, merge, switch branches or otherwise modify Git repository state without explicit Product Owner authorization.
- **Architecture approval boundary:** Checkpoint 003 architecture approval does not authorize application development, database migrations, infrastructure deployment or production changes.

## Repository / Git governance — Product Owner decision, 10 December 2026
- **Repository:** One repository at `D:\School-ERP`, with no worktrees.
- **Foundation checkpoint on `main` (approved target branch):** The existing Authentication Framework, Trust Foundation, implemented School Foundation (organization/school/campus and shared platform capabilities), shared frontend design system, related backend/frontend tests, database migrations through `0020`, environment-safety infrastructure and approved/consolidated project documentation are to be integrated directly into `main`. The root-level `School_ERP_MVP_Activity_Tracker.xlsx` is deliberately retained and approved for Git tracking (it replaced `School_ERP_MVP_Activity_Tracker_Scope_Aligned.xlsx` as the authoritative tracker; Product Owner, GIT-CHECKPOINT-002, 10 December 2026). It must not be excluded or moved merely because it is an Excel workbook.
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
