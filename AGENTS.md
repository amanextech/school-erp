# School ERP — Mandatory Agent Operating Instructions

**Authority:** Approved product requirements and governance for the `D:\School-ERP` repository. Applies to **Antigravity**, **Claude**, and any other coding agent. Read at the start of **every assignment**, including documentation-only work. This is a living document; changes require Product Owner approval.

## Required reading, in order
1. This root `AGENTS.md`.
2. `docs/PRODUCT-SCOPE.md`.
3. `docs/ARCHITECTURE-DECISIONS.md`.
4. `docs/AUTOMATION-PRINCIPLES.md`.
5. `docs/IMPLEMENTATION-ROADMAP.md`.
6. `docs/CI-CD-FOUNDATION.md` when working on code, dependencies, testing or CI/CD.
7. Any closer-scope `AGENTS.md` (e.g., `web/AGENTS.md`) before editing files under that directory. Preserve and follow those instructions where consistent with approved product decisions.

If a required file is missing or unreadable, stop and report. If instructions conflict, do not silently choose one: identify the conflict and request a Product Owner decision. The Product Owner's explicit, latest approved decisions govern; update documents only after approval.

## Product non-negotiables
- **Customer autonomy:** authorized school/trust administrators must manage supported hierarchies, policies, permissions and legitimate exceptions through the UI, without vendor tickets or code edits.
- **Automation-first, human-by-exception:** routine eligible tasks run without user intervention; request input only for missing information, discretionary/regulated approvals, ambiguous cases or failures that cannot safely self-recover.
- **Multi-tenant and multi-school:** enforce isolation across customer organizations and granular access across schools, departments and academic structures. A user may have access to multiple schools.
- **Configurable policies:** scoped, effective-dated, versioned, explainable, previewable, auditable and safely reversible/waivable when permitted. Never treat arbitrary code execution as a policy editor.
- **Data integrity, privacy and safety:** protect student/guardian records; never silently rewrite historical transactions; no duplicate admissions, receipts or penalties on task retries.
- **MVP:** Admissions, Student Management and Student Fee Management only, plus essential shared administration, authorization and automation foundations. Do not broaden into full accounting or other school modules without approval.
- **Pilot:** three differently structured schools and approximately 3,000 **entirely synthetic** student records with realistic related admissions, guardians, academic and fee data, isolated from real customer data.

## Authorized agent roles (current operating arrangement)

- **Claude Desktop (Code) — Backend:** Responsible for Python/FastAPI backend development, MariaDB integration, database migrations, backend services, API development, backend tests and PDF/document generation when assigned.
- **Antigravity — Frontend:** Responsible for Next.js, React, TypeScript, responsive web interfaces, frontend integrations and frontend tests. Future mobile frontend development may be assigned after separate authorization.
- **Shared governance:** Both agents must read the root `AGENTS.md` and all relevant project architecture and governance documents before beginning every assigned task.
- **Contract coordination:** Backend API contracts and frontend integration expectations must be agreed before dependent development work.
- **Scope discipline:** Agents must work only within the specifically authorized task scope. Cross-stack changes require explicit authorization.
- **Git restrictions:** Neither agent may stage, commit, push, merge, switch branches or otherwise modify Git repository state without explicit Product Owner authorization.
- **Architecture approval boundary:** Checkpoint 003 architecture approval does not authorize application development, database migrations, infrastructure deployment or production changes.

## Repository / Git governance
- Single repository and working directory: `D:\School-ERP`; no worktrees.
- `main` contains only approved, tested, integrated changes. Work on the authorized `feature/*` branch.
- **No `git add`, commit, push, merge, rebase, branch changes, PR creation or other repository-state changes without explicit Product Owner authorization.** Read-only Git inspection is permitted. Never deploy or access production without authorization.
- Follow the verified Fast CI and Full CI process and do not bypass required checks. Do not weaken CI to force green builds.
- Local work may be performed as specifically assigned. Document every changed file, test result and known limitation.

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
