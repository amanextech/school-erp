# School ERP — Documentation Consolidation & Replacement Guide

**Prepared:** 10 December 2026 | **Basis:** 14 user-uploaded Markdown documents plus the provided RCA-001, RCA-002 and Git-audit reports. **No live repository inspection or editing was performed.**

## Deliverable organization

The 14 uploaded documents become **10 active Markdown documents**, plus this guide. Originals are retained separately in the ZIP archive under `originals/` to protect historical design evidence and permit comparison. Replace repository files only after reviewing the pending GIT-RECON-001 outcome.

| Active output | Uploaded sources | Change |
|---|---|---|
| `AGENTS.md` | `AGENTS(1).md` | Retained; added post-foundation operating note; does not change Git authorization rules. |
| `PRODUCT-SCOPE.md` | `PRODUCT-SCOPE(4).md` | Retained; clarified foundation versus planned business modules. |
| `ARCHITECTURE-DECISIONS.md` | `ARCHITECTURE-DECISIONS(4).md` | Retained full decision register and 102 approved decision records; added implementation status. |
| `AUTOMATION-PRINCIPLES.md` | `AUTOMATION-PRINCIPLES(4).md` | Retained; chronology/verification notice. |
| `IMPLEMENTATION-ROADMAP.md` | `IMPLEMENTATION-ROADMAP(5).md` | Retained; added current foundation/verification status and next steps. |
| `CI-CD-FOUNDATION.md` | `CI-CD-FOUNDATION(3).md` | Retained; flagged outdated auth/CI claims and pending hosted CI evidence. |
| `CLOUDFLARE-PQC-POC-REPORT.md` | `CLOUDFLARE-PQC-POC-REPORT(2).md` | Retained standalone; exact four-gate measurements and limits preserved. |
| `FOUNDATION-API-REFERENCE.md` | `AUTH-API-HANDOVER.md`, `TRUST-API-HANDOVER.md` | Two API handovers combined; full original content retained in named parts. |
| `FOUNDATION-RISKS-AND-INCIDENTS.md` | `FOUNDATION-TECHNICAL-RISKS.md`, `INCIDENT-REGISTER.md` | Risk and incident registers combined with explicit separation; original incident text retained unchanged in section. |
| `CP004-INTEGRATED-DATA-DESIGN.md` | 3 CP004 blueprint/entity/readiness files | All three preserved in full as labeled parts; clear warning for historical MFA proposal and already implemented M1 foundations. |

## Replacement and link precautions

1. Do **not** automatically delete the old repository documents. The current Git audit includes the individual `AUTH-API-HANDOVER.md`, `TRUST-API-HANDOVER.md`, `FOUNDATION-TECHNICAL-RISKS.md` and `INCIDENT-REGISTER.md`; replacing/renaming them changes the pending 157-file commit manifest. Obtain the revised GIT-RECON-001 inventory and update its commit groups.
2. Repo-relative links to the former CP004, Auth/Trust and incident documents need a repository-wide link audit, including `web/AGENTS.md`, `backend/README.md`, source comments and other docs not uploaded here. Links with old `#anchors` will not necessarily survive consolidation; review and update those references explicitly.
3. **Historical incidents remain immutable.** The combined record includes the source incident entry unchanged; do not reinterpret absence of recorded data loss as proof of no loss.
4. Do not strip historical approved decision IDs, original proposed design statuses or legal questions. The 74 candidate entities are proposals, not a mandate to migrate.
5. The latest full test result (1,203 passed) is Antigravity-reported and has a verification-evidence discrepancy raised by Claude. GIT-RECON-001 must resolve it; do not claim hosted CI passed.
6. No source code, databases, Git state, Docker volumes, PQC tunnel configuration or environment secrets are modified by this documentation package.

**Status note — 10 December 2026 (GIT-FINAL-FIX-001, GIT-CHECKPOINT-001):** precautions 1, 2 and 5 are closed. The Product Owner retired the original documents (the four untracked handover/register files no longer exist; the three tracked CP004 files are deleted in the foundation checkpoint), and the commit groups were revised to the 160-path inventory. The link audit found and repointed the stale references in `FOUNDATION-RISKS-AND-INCIDENTS.md`, `FOUNDATION-API-REFERENCE.md` and `web/src/lib/api/messages.ts`; the old CP004 filenames cited as historical sources inside `CP004-INTEGRATED-DATA-DESIGN.md` are left as written. GIT-RECON-001 confirmed the 1,203-pass run covered the current source; hosted CI has not run.

## Suggested adoption order (after GIT-RECON-001)

Review active documents; reconcile evidence; audit links; decide whether to keep compatibility redirects for old document names; replace approved files; then create a separate Product Owner-authorized Git documentation commit. The ZIP also includes originals to prevent accidental loss.
