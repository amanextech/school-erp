# VEENAKSHARA — Current Project Handover & Continuation Guide

> **`RBAC-DB-BE-REMEDIATION-001` (22 December 2026): RBAC Database and Backend gaps G-01 to G-19 remediated and developer-verified; independent acceptance pending; RBAC frontend development suspended.** `school_erp_dev` is at revision `0047` (146 tables, 4 triggers, 127 permissions); the remediation added no migration, permission or template change. Decisions PO-1 to PO-19: `DEC-RBAC-CLOSURE-001`. Architecture: [RBAC-AUTHORIZATION-ARCHITECTURE.md](RBAC-AUTHORIZATION-ARCHITECTURE.md). Evidence: Reports\RBAC `RBAC-DB-BE-REMEDIATION-001-*`. Not available in this repository: the ASUS-laptop historical verification reports; nothing was reconstructed. `SCH-014` / `RISK-SF-010` (frontend) stays open. Nothing committed.

> **`SCHOOL-REGRESSION-001` (20 December 2026):** Fresh comprehensive School Foundation regression completed on `D:\School-ERP\Main` (`main` @ `15d16aa` + uncommitted working tree). Implemented scope **`PASS`**; overall milestone **`PARTIAL`** (**`104/105`** recommended Completed; **`SCH-014` FE stays `Pending`** on `RISK-SF-010` delegation grant lifecycle). Disposable DB/backend (`8b1cabb6`): **`1,370/1,370`** (42 files, backup/restore/restart/damaged-backup drills verified); unit/structural: **`209` passed, `1` skipped**; Frontend: `tsc` `0`, ESLint `0`, full Vitest **`1,106/1,106`** (`51/51` files), `next build` **`92/92`**; E2E: **`15/15`** (`1859ffe6`, `7d057e77`, `25e694a2`). Evidence: `D:\School-ERP-Verification-Evidence\SCHOOL-REGRESSION-001\`. Suitable for a **controlled Product Owner Git checkpoint**; nothing committed.

> **School Foundation Consolidated Acceptance Verification (20 December 2026):** `PARTIAL` — **`104/105`** recommended Completed (`35/35` DB, `35/35` BE, `34/35` FE); **`SCH-014`** remains `Pending` solely on the delegation grant lifecycle (`RISK-SF-010`, comprehensive RBAC initiative). Extended `school-settings.spec.ts` Test 6 verified typed `planned_capacity` thresholds end-to-end in real browser (`6/6`, `FOUNDATION-CLOSURE-002-eb59ed77`). Uncovered APIs: `122` of `579` (`0` genuine School Foundation functional gaps). Database unchanged at `0043`; nothing committed. Record: [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md).

> **`SCH-014-EXT-001` (20 December 2026):** Antigravity implemented and verified typed Academic Capacity approval thresholds (`planned_capacity`; `GT`, `GTE`, `LT`, `LTE`, `BETWEEN`) with overlap conflict refusal, non-mutating preview (`GET /approval-policy-rules/resolve?planned_capacity=...`), server-authoritative capacity submission, and audit evidence (`matched_threshold_json`, `evaluated_metrics`). Backend `test_sch014_thresholds.py` `3/3` (`task-507`), `test_sch014_approval_precedence.py` + `test_sch026_capacity_approval_bg1.py` passed (`task-493`); Frontend `tsc` 0, ESLint 0, Vitest `7/7` + `450/450` contract, Playwright E2E `5/5` (`FOUNDATION-CLOSURE-002-6bcaf70f`). **Delegation grant lifecycle (`allow_delegation = true`) remains fail-closed pending the comprehensive RBAC initiative**, so `SCH-014` remains **`Pending`**. Database unchanged at `0043`; uncovered API operations `122`; nothing committed. Record: [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md).

> **`SCH-FE-015-033-034-R1` (20 December 2026):** Antigravity implemented and verified `SCH-033` (School Setup Readiness), `SCH-034-R1` (real CSV dry-run/execute/DB/duplicate/batch-lookup E2E), and `SCH-015` reconciliation. Uncovered API operations `123 → 122`; `tsc` 0, ESLint 0, Vitest `452/452`, Playwright E2E `4/4` (`FOUNDATION-CLOSURE-002-d6e2bd59`). Database unchanged at `0043`; nothing committed. Record: [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md).

> **`SCH-FE-031-034-032` (20 December 2026):** Antigravity implemented and verified `SCH-031` (Numbering Schemes), `SCH-034` (Bulk Master Data), and `SCH-032` (Academic Year Rollover). Uncovered API operations `132 → 123`; `tsc` 0, ESLint 0, Vitest `455/455`, focused backend `9/9`, Playwright E2E `5/5` (`FOUNDATION-CLOSURE-002-b9976586`). Database unchanged at `0043`; nothing committed. Record: [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md).

> **`SCH-FE-014-020` (20 December 2026):** Antigravity implemented and verified the consolidated School Settings UI (`SCH-014` approval rules, `SCH-020` institutional policies, and operational settings; uncovered API operations `148 → 132`), Playwright E2E (`5/5`, `FOUNDATION-CLOSURE-002-04985d45`), `SCH-026` fix (`7/7`), and `SCH-027` 7-suite rerun (`289/289`). Database unchanged at `0043` (`role_permission = 345`, attributed read-only: `+88` from `FE-ACCESS-001-R1`). Nothing committed; `SCH-014` delegation/thresholds/multi-step and `SCH-020` downstream consumers remain documented functional gaps. Record: [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md).

> **`LAPTOP-SWITCH-001` (20 December 2026):** parallel development is discontinued; work on `main` only, one laptop at a time, new migrations from `0044`. Procedure: [PARALLEL-WORKSTREAMS.md](PARALLEL-WORKSTREAMS.md). Statements below about two workstreams or Antigravity/Claude directory ownership are history.

> **Update, 19 December 2026:** `school_erp_dev` is at `0043` (`MIG-SCH-0043-001`, 19 December 2026): 139 tables, 4 triggers, 124 permissions, 824 application and 244 authority write grants, no `DELETE`. Activated from commit `e03f6a7`. Technical completion only: Product Owner acceptance and production readiness are not claimed. Statements below about earlier revisions are history.

**Prepared:** 2026-12-17, reconciled by `PRE-COMMIT-DOCUMENTATION-RECONCILIATION-0041` (`0029`–`0041` activated on `school_erp_dev`; School Foundation and Trust Foundation (`TRUST-015`–`TRUST-019`) Database and Backend milestones closed for development scope, risks retained; **not production ready**)
**Repository:** `D:\School-ERP` (branch `main`, committed baseline `397de05`, level with `origin/main` when checked on 17 December 2026; the `0036`–`0041` migrations, related application, test and infrastructure changes and this documentation are **uncommitted** pending the Product Owner's Git checkpoint)
**Authority:** Self-contained continuation document for a new Solution Architect (ChatGPT) conversation or implementation agent. **Do not reopen accepted milestones or repeat completed codebase audits without new evidence of a regression.**

---

## 1. Project Identity, Architecture & Technology Stack

- **Product:** **VEENAKSHARA** (वीणाक्षर / વીણાક્ષર) — Multi-Tenant School Management ERP by AMANEX Tech Services LLP. Brand guidelines: [`docs/BRAND-GUIDELINES.md`](BRAND-GUIDELINES.md). Technical identifiers keep their `school_erp` / `School ERP` names.
- **Release 1 MVP Scope:** Admissions (`MOD-01`), Student Management (`MOD-02`), and Student Fee Management (`MOD-03`), built on Authentication, Trust Foundation, School Foundation, and Platform Administration ([`docs/PRODUCT-SCOPE.md`](PRODUCT-SCOPE.md)). **Foundation MVP scope revised 15 December 2026:** 19 Trust Foundation and 35 School Foundation activities, 54 in total (see §6).
- **Stack:**
  - **Backend:** Python `3.13.18`, FastAPI `0.165.2`, SQLAlchemy, Alembic (`backend/.venv`, `uv`).
  - **Database:** MariaDB `11.8.10` (`school-erp-mariadb` Docker container on `127.0.0.1:3306`), three least-privilege DB accounts (`school_erp_app`, `school_erp_authority`, `school_erp_migrator`).
  - **Frontend:** Next.js `16.5.0`, React `19.3.1`, TypeScript `5.9.3` (`web/`, `pnpm`, Playwright `1.65.2` + Microsoft Edge).

---

## 2. Current Database Revision & Schema Status

- **Repository Alembic Head:** **`0041`**, activated on `school_erp_dev` on 17 December 2026 (`0036` earlier that day; `0035` on 16 December under `MIG-EXCEPTION-0035`). Never rewrite `0029`–`0041`.
- **Persistent `school_erp_dev` (`school-erp-mariadb`):** **`0041`**, `97` tables, `55` permissions, `119` `role_permission` rows, authorization clock with 2 triggers, `alembic check` clean; pre and post backups restore-verified ([INFRASTRUCTURE-AND-DATABASE.md](completed-work/INFRASTRUCTURE-AND-DATABASE.md)). Application sign-in of the three QA accounts (Platform Owner, Trustee, Principal) was verified on a disposable restore of the post-activation `0041` backup (`SIGNIN-VERIFY-0041`, `15/15`); that exercise did not touch this database. The `0036`–`0041` code is uncommitted; do not run code older than it against this database.
- **Legacy `school_erp_test`:** Untouched at `0019` (`38` tables, `25` table grants); retirement deferred.

---

## 3. Completed Foundations & Platform Administration Milestone (`PLAT-001`–`040`)

- **Accepted Foundations:** Authentication (`AUTH-001`–`021`), Trust (`TRUST-001`–`014`), Security Foundation (`SECURITY-FOUNDATION-001`), Brand (`BRAND-001`), Legal/Privacy (`PRIVACY-LEGAL-001-BE`, `PRIVACY-001-FE-03-FE-04`), Owner/Operator CLI Activation (`OWNER-ACTIVATION-001`, `PLATFORM-ACCOUNT-001`).
- **Platform Administration (`PLATFORM-BACKEND-001`–`004` & `PLATFORM-COMPLETION-001`):**
  - **Batch 1 (`F-01`, `F-05` — ACCEPTED):** Last-effective-owner invariant (`_active_owners`/`_keep_an_owner`) & disposable `0022` migration/CI tooling (`invoke-disposable-migration.ps1`).
  - **Batch 2 (`F-02`, `F-03`, `F-04`, `F-06` — ACCEPTED):** Operator sign-in readiness, directory pagination/totals, support grant overview semantics, exact idempotency (`starts_at_explicit`, migration `0023` activated on `school_erp_dev`).
  - **Batch 3 (`PLAT-024`, `PLAT-026`, `PLAT-027`, `PLAT-028`):** First-admin invitation tracking, dedicated Platform Operator invitation persistence (`0024` activated on `school_erp_dev`) + 48h hashed token lifecycle, operator activate/suspend, and fixed Platform role catalogue/grant/revoke.
  - **Batch 4 (`PLAT-032`, `PLAT-034`):** Owner-only unified security-event feed (`GET /platform/security-events`) and HTTP emergency suspension & independent 24h review APIs (`/platform/emergency-suspensions*`, preserving `PLATFORM_SECURITY` separation-of-duties).
  - **Phase 1–5 (`PLAT-030`, `PLAT-035`, `PLAT-036`, Consolidated Frontend, `PLAT-037`–`040`):**
    - Privileged operator recovery readiness & session-reset APIs (`/platform/operators/{id}/recovery-{status,reset}`) and sole-administrator recovery case APIs (`/platform/recovery-cases*`).
    - Read-only redacted approvals overview (`GET /platform/approvals`).
    - Consolidated Next.js `/platform/*` frontend (including `/platform/invitations/accept`, `/platform/security`, `/platform/approvals`, `AdminInvitationHistory`, `OperatorDetailPanel`, `OperatorInvitationsTab`, `SecurityEventsPanel`, paginated `SupportAccess`) + `web/tests/contract/openapi.json` synchronized.
  - **Audit Remediation (`PLATFORM-AUDIT-REMEDIATION-001`, 2026-12-14):** Resolved **12/12** independent audit findings (`A02-01`–`A02-12`) and `16.1`–`16.4`, and activated migration `0025` (`0024 -> 0025`) on persistent `school_erp_dev` with verified pre/post backups and disposable restore drills.
  - **Consolidated 5-Phase Frontend Remediation (`FOUNDATION-REGRESSION-REMEDIATION-001`, 2026-12-14 — ACCEPTED BY TECHNICAL ARCHITECT FOR CONTINUED DEVELOPMENT):** Remediated all confirmed Phase 1–5 findings (`DEF-P1-001` authenticated empty-dashboard shell, `DEF-P1-002` context-specific legal navigation/Back CTA, `DEF-P1-003` test publish-await drift, `DEF-P3-001` least-privilege `TrustShell` without `organization.view`, `ACC-P5-001` mobile `.pa-backdrop` accessible name/`aria-hidden`/focus restore), 2 newly discovered defects (`REM-NEW-001` `ProfileNameCard` save banner, `DEF-P2-NEW-001` `PlatformPrivacyRequests` `COMPLETED` → `RESOLVED` + `AWAITING_REQUESTER`), 2 usability improvements (`OBS-P1-001` `/account` personal name editor, `OBS-P3-001` permission-aware School selector for invitations/role assignments), and 8 test-maintenance items (`DEF-P1-004A..F`, `TM-P2-001`, `TM-P3-001`). Database remained at revision `0025` (no new migration); persistent databases were untouched; disposable Docker resources were cleaned up (`0` remaining).
  - **Latest Verification Evidence:**
    - **Backend & DB (`infrastructure/verify-environment.ps1`, disposable MariaDB `0025`, `alembic check` clean, backup/restore/restart drills verified):** Historical full Backend regression prior to targeted test fixes: **`1,647 passed, 13 failed, 0 skipped`** (`662.66s`). Subsequent focused Backend verification after targeted fixes across all `6` affected test files: **`337 passed, 0 failed`** (`311/311` across `test_authn_accounts`, `test_privacy_legal_001`, `test_org_boundaries`, `test_suspension_review`, `test_foundation_fix_002`; `26/26` in `test_sole_admin_recovery`). Prior security/audit subset: **`745/745`**. (A fresh `1,660/1,660` full Backend run was not executed on the final source.)
    - **Frontend Static, Unit & Build (post-final-edit):** Vitest **`465/465`** (`27/27` files), TypeScript `tsc --noEmit` **`0` errors**, ESLint **`0` errors and `0` warnings**, Next.js production `next build` **passed (`63` routes)**.
    - **Headless Browser Playwright (`channel: "msedge"`, `-Turnstile`):** **`73` passing tests** across multiple runs (`64` before the final `privacy.tsx` fix across legacy, Phase 1–5, and `remediation-001.spec.ts`; `9` after the final `privacy.tsx` fix: `closure-verification.spec.ts` `6/6` and `expanded-p5.spec.ts` `3/3`), including `190` viewport-route checks across `19` routes (`0` horizontal overflow) and selected accessibility checks across `11` routes (`0` reported issues within tested scope; no formal accessibility certification). (A fresh consolidated `73/73` browser run was not executed on the final source.)

---

## 4. Tracker Completion Summary (Reconciled `PLAT-001`–`040`)

*(Note: **The MVP Activity Tracker is maintained exclusively by the Product Owner.** The only tracker is `C:\Users\amitk\OneDrive\VEENAKSHARA_MVP_Activity_Tracker.xlsx`; repository copies are intentionally discontinued. Implementation agents never modify it; the figures below are the verified status reconciliation reported for Product Owner update.)*

| Scope | Database | Backend | Frontend | Overall |
|---|---:|---:|---:|---:|
| **Platform Administration** | 100.00% (`40/40`) | 100.00% (`40/40`) | 100.00% (`40/40`) | **100.00% (`120/120`)** |
| **Entire MVP** | 52.22% (`106/203`) | 51.72% (`105/203`) | 50.25% (`102/203`) | **51.40% (`313/609`)** |

---

**16 December 2026 (read-only):** School Foundation reads Database `35`/35, Backend `32`/35, Frontend `4`/35. The table above is the older basis and was not recomputed.

---

## 5. Recommended Next Milestone & Pending Qualification

- **Current position (17 December 2026):** the School Foundation and Trust Foundation (`TRUST-015`–`019`) **Database and Backend milestones are closed for development scope** by the Product Owner; migrations `0029`–`0041` are activated on `school_erp_dev`. Saved tracker (read-only check, 17 December): School DB `35`/35, Backend `35`/35, Frontend `4`/35; Trust `TRUST-001`–`019` Database and Backend complete, Frontend complete for `001`–`014` and pending for `015`–`019`. **Frontend implementation, browser acceptance and production qualification remain separate and outstanding.** Three separate exercises are on record: (1) an independent School and Trust Foundation assessment (54 activities: 35 School and 19 Trust; zero confirmed defects; four workstream-level PASS recommendations; supplied by the Product Owner on 17 December, the report itself is not stored in the repository); (2) `SIGNIN-VERIFY-0041` (disposable runtime verification of the three QA accounts, `15/15`); (3) the persistent activation of `0037`–`0041` (`TRUST-FOUNDATION-CLOSURE-001`). Zero confirmed defects does not remove the open risks (`RISK-001`, `RISK-002`/`002-B`, `RISK-SF-001`/`002`), the outstanding targeted independent re-check of the two `0035` corrections, open Product Owner decisions or the production limitations. Details: [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md), [TRUST-FOUNDATION.md](completed-work/TRUST-FOUNDATION.md).
- **Next:** Product Owner Git checkpoint of the uncommitted `0036`–`0041` work → targeted independent re-check of the `0035` corrections (not explicitly resolved by the assessment evidence on record) → open Product Owner decisions → consolidated Foundation Frontend (starting with `web/tests/contract/openapi.json` synchronization for `SCH-*` and `TRUST-015`–`019`) → browser acceptance → production qualification and final acceptance.

  No Admissions, Student Management or Student Fees implementation is authorized.
- **Operating model (`AGENTS.md`):**
  - **Claude Code:** primary Database, Backend and Frontend development, focused testing, remediation and implementation documentation (22 December 2026).
  - **Antigravity:** independent technical assessment, security review, detailed regression verification and verification evidence.
  - **ChatGPT:** technical architecture, requirements, acceptance criteria, implementation planning and technical acceptance review.
  - **Product Owner:** product decisions, scope approval, persistent migration approval, tracker maintenance, Git, production authorization.
- **Pending production qualification:** real production owner provisioning, production email/SMS providers, production Turnstile keys, hosted GitHub CI qualification, legacy `school_erp_test` retirement, formal accessibility certification, and full regression at the release milestone. Production qualification is **not** completed.
- *(Superseded 15 December 2026: the earlier statement that `school_erp_dev` is "now at `0027`" and that the next milestone is the remaining `SCH-013`/`014`/`015`/`020` work. The persistent revision is `0028`, and that work is now the candidate `SCHOOL-FOUNDATION-005`.)*

## 6. Revised Foundation MVP Scope, Sequence & Outstanding Decisions (`PRODUCT-SCOPE-REVISION-001`)

- **Scope (approved, `G-1`):**
  - Trust Foundation: `TRUST-001`–`014` plus `TRUST-015`–`019` = **19**.
  - School Foundation: `SCH-001`–`020` plus `SCH-021`–`035` = **35**.
  - **54** combined.
  - `TRUST-020`–`022` deferred.

  Authoritative definition: [PRODUCT-SCOPE.md — Foundation MVP Scope](PRODUCT-SCOPE.md#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001).
- **Sequence (approved, `PSR-02`):** School Foundation first, then Trust Foundation, with no alternating. Frontend is a consolidated pass after Database and Backend acceptance.
- **Shared services, separate acceptance (`PSR-03`):** these pairs keep separate business acceptance: `TRUST-016`/`SCH-028`, `TRUST-017`/`SCH-029`, `TRUST-019`/`SCH-030`, `SCH-031`/`STU-018`, `SCH-034`/`OPS-010`.
- **Appointments are not permissions (`PSR-04`).**
- **Outstanding Product Owner decisions:**
  - `G-2` document storage (development/pilot configuration, file types, size limits, malware scanning, production provider, retention).
  - `G-3` branding reach.
  - `G-4` default Principal permissions.
  - `G-5` governance personal data fields.
  - `G-6` capacity precedence and approval.
  - `G-7` numbering rules (format, reset, gap, void, legal and financial restrictions).
  - Governing Principal cardinality.
  - School-level privacy ownership.
  - Permanent School closure.
  - Educational validation of starter board templates.
  - Actual mandatory regulatory document requirements.
  - Production legal-policy validation.
  - Commercial entitlement and pricing.
  - Production infrastructure.

  Technical recommendations exist for `G-2`–`G-7` but are **not** approved ([ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md#product-scope-revision-001--expanded-foundation-scope-and-shared-service-direction-15-december-2026)).
- **Migration strategy (`MIG-01`–`MIG-05`):** milestone-based persistent activation; complete-chain disposable verification for every batch; non-transactional MariaDB DDL recovered from verified backups; production baseline consolidation is an evaluation only.
- **Documentation ownership:** Claude Code is the only authorized documentation editor during `PRODUCT-SCOPE-REVISION-001`. Antigravity does not modify project documentation; it may read it for independent assessment (Product Owner, 22 December 2026, root [`AGENTS.md`](../AGENTS.md)).
- **Tracker note:** the tracker percentages in §4 were computed on the pre-revision 203-activity basis. The Product Owner maintains the workbook; agents do not modify it.

## 7. Authoritative Permanent References

- [`docs/completed-work/PROJECT-STATUS.md`](completed-work/PROJECT-STATUS.md) — Single authoritative current-status entry point.
- [`docs/completed-work/PLATFORM-ADMINISTRATION.md`](completed-work/PLATFORM-ADMINISTRATION.md) — Platform Administration implementation record (`PLAT-001`–`040`).
- [`docs/completed-work/INFRASTRUCTURE-AND-DATABASE.md`](completed-work/INFRASTRUCTURE-AND-DATABASE.md) — MariaDB schema and revision history, backup checksums, and verification harness record.
- [`docs/completed-work/MILESTONE-REGISTER.md`](completed-work/MILESTONE-REGISTER.md) — Historical & recent milestone evidence register.
- [`docs/FOUNDATION-API-REFERENCE.md`](FOUNDATION-API-REFERENCE.md) & [`web/tests/contract/openapi.json`](../web/tests/contract/openapi.json) — Authoritative API & OpenAPI contract.

## 8. RBAC initiative backlog (dedicated initiative, not started)

The comprehensive RBAC initiative is a separate, not-yet-started piece of work (`RISK-SF-011`). Items it must settle, among others:

1. Default School Administrator / Principal bundle for production, including the School governance, branding and document permissions (`RISK-SF-011`).
2. **Reconsider explicitly the seven permissions deferred for the QA Principal by `DEV-RBAC-001` (20 December 2026):** `academic_capacity.approve`, `approval_policy.manage`, `role.manage`, `membership.manage`, `school.administer`, `student_government_id.reveal`, `student_privacy.approve`. Their absence from the development account is a **temporary development-account decision, not a product-wide role definition**.
3. Separation of duties for approvals (requester versus approver), including capacity approval.
4. A supported way to review effective permissions per account and workspace.
5. Stale-write protection for role permission edits: they do not advance the role's `row_version` (`RISK-SF-011`, found in `FE-ACCESS-001-R1`).
6. Who may record and void historical configuration (`school.administer` on top of the ordinary permission, so the default Principal cannot); unchanged by `DEC-SCH-027` pending this initiative.
7. Whether a caller who may end or cancel a Campus assignment should be able to see the Campus working patterns and shifts it affects without School academic access (`SCH-FE-027-R2` shows such a caller a general warning).
