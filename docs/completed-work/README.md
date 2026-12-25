# School ERP — Engineering Knowledge Base

This directory (`docs/completed-work/`) is the permanent, authoritative engineering knowledge base for `D:\School-ERP`. It records what is actually implemented, verified, blocked, or deferred so new AI-agent conversations (ChatGPT, Claude, Antigravity) can resume work without repeating completed audits.

---

## 1. Recommended Reading Order for New Sessions

1. [AGENTS.md](../../AGENTS.md) — Mandatory governance, scope, Git, and database safety rules.
2. [PROJECT-STATUS.md](PROJECT-STATUS.md) — **Single authoritative entry point** for current implementation status, blockers, and next work.
3. **Only the relevant module document** below for your assigned task:
   - [INFRASTRUCTURE-AND-DATABASE.md](INFRASTRUCTURE-AND-DATABASE.md)
   - [AUTHENTICATION.md](AUTHENTICATION.md)
   - [TRUST-FOUNDATION.md](TRUST-FOUNDATION.md)
   - [SCHOOL-FOUNDATION.md](SCHOOL-FOUNDATION.md)
   - [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md)
4. [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) — Chronological record of executed activities and verification outcomes.
5. Supporting product/architecture baselines as needed: [PRODUCT-SCOPE.md](../PRODUCT-SCOPE.md), [ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md), [AUTOMATION-PRINCIPLES.md](../AUTOMATION-PRINCIPLES.md), [IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md), [FOUNDATION-API-REFERENCE.md](../FOUNDATION-API-REFERENCE.md), [FOUNDATION-RISKS-AND-INCIDENTS.md](../FOUNDATION-RISKS-AND-INCIDENTS.md), [CI-CD-FOUNDATION.md](../CI-CD-FOUNDATION.md), [BRAND-GUIDELINES.md](../BRAND-GUIDELINES.md).

---

## 2. Document Ownership Model

| Document | Authoritative Ownership |
|---|---|
| `docs/completed-work/PROJECT-STATUS.md` | Current implementation status, workstream readiness, active blockers, and immediate continuation point. |
| `docs/completed-work/*.md` (module docs) | Module-wise implemented capabilities, code references, verification evidence, gaps, and limitations. |
| `docs/completed-work/MILESTONE-REGISTER.md` | Chronological log of completed engineering, audit, migration, and QA milestones. |
| `docs/PRODUCT-SCOPE.md` | Approved business requirements and Release 1 MVP scope. |
| `docs/ARCHITECTURE-DECISIONS.md` | Approved architecture decisions: 102 historical checkpoint records (`ADR-001`–`014`, Checkpoint `003`/`004`) plus later approved records (catalogue `CAT-*`, identity `BRD-001`, security and Milestone 1A records), and supersession history. |
| `docs/AUTOMATION-PRINCIPLES.md` | Approved policy, approval-engine, and automation principles. |
| `docs/IMPLEMENTATION-ROADMAP.md` | Planned module sequence and dependencies. |
| `docs/FOUNDATION-API-REFERENCE.md` | Detailed Auth and Trust REST API reference. |
| `docs/FOUNDATION-RISKS-AND-INCIDENTS.md` | Open technical risk register and immutable historical incident records (`INC-001`). |
| `docs/CI-CD-INSTRUCTIONS.md` | Mandatory CI/CD and developer-testing policy; CI failure and root-cause register. |
| `docs/CI-CD-FOUNDATION.md` | Fast CI / Full CI workflows and toolchain baselines. |
| `docs/BRAND-GUIDELINES.md` | VEENAKSHARA product identity: name, approved logo artwork, colours, logo/emblem/favicon usage and the application-bar convention. |
| `docs/CP004-INTEGRATED-DATA-DESIGN.md` | Historical and proposed logical data-design reference (74 candidate entities; not a migration mandate). |
| `docs/CLOUDFLARE-PQC-POC-REPORT.md` | Standalone technical evidence report for the hybrid post-quantum POC. |
| `C:\Users\amitk\OneDrive\VEENAKSHARA_MVP_Activity_Tracker.xlsx` (outside the repository; repository copies are intentionally discontinued) | Programme-level activity tracker (activity IDs, priority, dependencies, delivery/acceptance status). Maintained exclusively by the Product Owner; never duplicate or modify. |

---

## 3. Standard Status Definitions

### Implementation Status
- **NOT STARTED** — No implementation exists.
- **IN PROGRESS** — Active authorized development underway.
- **PARTIALLY IMPLEMENTED** — Core pieces exist, but required capabilities or flows are missing.
- **IMPLEMENTED** — Required scope is built in code.
- **DEFERRED** — Explicitly postponed by Product Owner decision.
- **SUPERSEDED** — Replaced by a newer approved design or implementation.

### Verification Status
- **NOT TESTED** — No automated or manual verification recorded.
- **PARTIALLY VERIFIED** — Some layers verified (e.g., unit/API), others blocked or unrun.
- **VERIFIED FOR TESTED SCOPE** — Executed tests passed within a defined, documented scope.
- **FAILED** — Verification ran and failed.
- **BLOCKED** — Cannot be tested due to a missing prerequisite or dependency.
- **NOT ESTABLISHED** — Historical evidence is missing or inconclusive.
- **NOT APPLICABLE** — No runtime verification applies.

### Acceptance Status
- **PENDING REVIEW** — Awaiting Product Owner / Architect review.
- **ACCEPTED FOR DEVELOPMENT** — Design/plan approved for implementation.
- **ACCEPTED FOR DEFINED MILESTONE** — Accepted for a specific local/dev milestone.
- **PRODUCTION QUALIFICATION PENDING** — Hosted CI, security, and operational readiness not yet qualified.
- **PRODUCTION ACCEPTED** — Explicitly approved by the Product Owner for production release.

---

## 4. Milestone Update & Governance Rules

- **Do not duplicate current-status tables** across `docs/` files; point to [PROJECT-STATUS.md](PROJECT-STATUS.md).
- **Preserve historical evidence:** Never erase immutable incident records (`INC-001`), approved decision IDs, or dated historical snapshots. Distinguish agent-reported historical evidence from directly observed verification.
- **Resolving conflicts:** If two documents conflict, do not silently pick one. Prefer: (1) latest explicit Product Owner decision, (2) verified source code + live DB state over outdated prose, and raise any unresolved policy conflict for Product Owner review.
- **When fresh technical investigation is required:** Only when relevant source code changed after the last documented update, new evidence contradicts recorded facts, a security-sensitive change requires current verification, or a migration/release gate requires it.
- **At milestone closure:** Update the affected module doc, `PROJECT-STATUS.md`, `MILESTONE-REGISTER.md`, and (if APIs or risks changed) `FOUNDATION-API-REFERENCE.md` / `FOUNDATION-RISKS-AND-INCIDENTS.md`.
