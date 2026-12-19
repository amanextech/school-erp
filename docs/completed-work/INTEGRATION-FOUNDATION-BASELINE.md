# Integrated Foundation baseline (INT-07)

**Status (18 December 2026):** source merge and reconciliation prepared on `integration/foundation-baseline`, **uncommitted**.
No migration was executed, no database was contacted, and nothing here is accepted. Database qualification is INT-08;
full CI and regression qualification is INT-09.

| Side | Commit | Alembic | Persistent `school_erp_dev` |
|---|---|---|---|
| Acer `main` (School and Trust) | `decd18c` | `0036`–`0041` | `0041` |
| ASUS `feature/student-foundation` | `b6798e0` | `0999`–`0989` | `0989` |
| Common ancestor | `397de05` | `0035` | — |

## Integration decisions

- Merge revision `0042` (parents `0041`, `0989`), no DDL. Activated revisions are unchanged.
- The permission catalogue is the union: 123 = 43 baseline + 12 Trust + 68 Student. Tests compare identities
  (`backend/tests/approved_permissions.py`), not totals.
- An unset School time zone now means `Asia/Kolkata` in Student code (`GUJARAT-FIRST-IST`); it meant UTC.
- History joined by a merge revision is shared: either workstream may add revisions after `0042`.
- The migration graph tests copy only the `0001`–`0035` baseline; the Student lifecycle rehearsals pin `0989`.

## Migration activation order (planned, not authorized)

The persistent database that will carry the integrated baseline is Acer's (`0041`). It needs the integrated
`provision-database.ps1`, which grants the migrator `CREATE, TRIGGER` on `authorization_clock`,
`academic_template` and `academic_template_version` before migration (`0040` creates triggers), and which
revokes and re-grants application privileges, so it is run again after migration. The ASUS database is not
synchronized to the integrated environment (decision below); a restored copy of its `0989` backup remains a
useful rehearsal start, and would need the template grants before `0040`.

## Product Owner decisions (18 December 2026, INT-07-R1)

- After integration both Claude accounts work on the Acer machine. The integrated environment is not
  synchronized to ASUS.
- (Target structure approved 19 December 2026: `ARCHITECTURE-DECISIONS.md`.)
- Directory and worktree restructuring is done separately, after integration acceptance. Until then the
  integration worktree is a temporary exception to the "no worktrees" rule in `AGENTS.md`.

## Open items for acceptance

1. Database rehearsals from `0035`, `0041`, `0989` and empty (INT-08).
2. Frontend contract coverage: the temporary baseline of 284 entries was approved (`INT-D01`, 19 December 2026)
   and applied under `INT-09-A`.
3. Fast CI does not run on `integration/**` branches; the backend job limit is 20 minutes and has not been
   measured for the combined suite.

## Product decisions D1–D3 (decided 19 December 2026; behaviour not yet changed)

D1 is decided by `INT-D02`, D2 by `INT-D03`, D3 by `INT-D04` (`ARCHITECTURE-DECISIONS.md`). Each needs its own
implementation assignment before Student Foundation acceptance. The table records the behaviour until then.

| # | Question | Behaviour today |
|---|---|---|
| D1 | May a class, section, stream, campus assignment or academic year be retired while students are enrolled in it? | Allowed; enrollments are not checked |
| D2 | For an institution with a historical non-IST zone, which date governs? | Student history and reports use IST; School code uses the stored zone. Newly configured institutions are IST, so both agree |
| D3 | Which progression rule applies when several match one source class? | The stream-specific rule, else the default, else the oldest |

## Incident during integration

At 19:01:24 on 18 December 2026 the files and index of the original worktree `D:\School-ERP` became those of
`b6798e0` while `main` stayed at `decd18c`. The Product Owner had attempted a branch switch from the Claude Code
extension in Antigravity at about that time; this is a plausible cause, not a confirmed one. After checking
that nothing unique existed there, the worktree was restored from `decd18c` with authorization. No content was
lost. When two agents share one machine, each needs its own working directory and neither should switch
branches in the other's.

## Student Foundation statuses for tracker consolidation

`STUDENT-FOUNDATION-001.md` records `STU-001`–`STU-029` as implemented in Database and Backend and **not accepted**.
No Student Frontend exists. The ASUS tracker copy is preserved separately and was not read or merged; the
consolidation must take each status from it, not from this file. The Acer tracker is unchanged.

## INT-09-A — Local integrated application qualification (19 December 2026, Claude Code; acceptance pending)

- **Backend:** 2,578 collected. 976 never previously run against the integrated source passed on disposable MariaDB at `0042`, in separate batches. The other 1,602 rest on the `INT-08` / `INT-08-R1` results (not rerun). This is **not** one full-suite run.
- **Frontend:** typegen, `tsc`, ESLint and production build passed; Vitest 767/767 (contract specs 353/353 rechecked).
- **Contract:** the live OpenAPI document equals `openapi.json` (562 operations); uncovered baseline 284 (`INT-D01`).
- **Browser (selected specs):** `auth` 8, `workspaces` 12, `trust` 6, `dashboard-workspaces` 1, `academics` 6, `school-ist` 8, `progression` 7 passed; specs sharing an owner or seed were run on separate stacks. Live Student API checks 12/12. The remaining specs were run in a second pass (below).
- **Browser (remaining specs, second pass, 19 December 2026):** every other spec run, each on its own disposable stack: 136 of 138 tests passed at first attempt. `trust-acceptance` AC-10 passed on rerun (intermittent). `phase4-security` `P4-SUP-PRIV-ROLE` does **not** pass as written (failed 2 of 2): it hits `RISK-010`; a diagnostic run with a temporary page-settled wait passed 2/2, and the wait was reverted. Cumulative: 185 of 186 tests have passed at least once. Test-only corrections: exact checkbox names in `phase3`/`phase4`; current refusal wording in `phase3`.
- **`INT-09-R2` (19 December 2026):** `RISK-010` corrected. Focused checks: `tsc` 0, ESLint 0, Vitest 538/538 in 18 files; browser `lifecycle` 5, `auth` 8 (with and without the workspaces seed), `phase4-security` 2, `trust-acceptance` 4, `workspaces` 12, `trust` 6, `phase3` 3, `platform-login` 3, `privacy-fe03-fe04` 1 passed. `dashboard-workspaces` fails on `RISK-011` (also on the unfixed files).
- **`INT-09-R3` (19 December 2026):** `RISK-011` corrected (deadlock 1213 between workspace selection and sign-out). Backend 44/44 affected tests plus the 3 new ones with audit assertions; browser `dashboard-workspaces` 1 (twice), `auth` 8, `lifecycle` 5, `trust-acceptance` 4, `workspaces` 12 passed. The full Backend and browser suites were not repeated.
- **`INT-09-B` (19 December 2026):** Product Owner accepted `RISK-011`. Backend CI split into a unit job and six database shards; Vitest added to Fast CI; Full CI outcome job added; Linux environment-variable fault in the harness corrected ([`CI-CD-FOUNDATION.md` §12](../CI-CD-FOUNDATION.md)). No hosted run yet.
- **`INT-09-C-R1` (19 December 2026):** hosted run `50443848524` on `0e945cf` failed; five findings corrected locally, recovery drills moved to Recovery CI, Fast CI reduced to a smoke selection ([`CI-CD-FOUNDATION.md` §13](../CI-CD-FOUNDATION.md)). No new hosted run.
- **Outdated test assertions corrected:** `test_audit_retention.py` (the `0040` template guards) and `trust.spec.ts` (a permission label that had become ambiguous; the workspace refusal wording). No application code changed.
- **Outstanding:** Ruff is neither configured nor installed; hosted CI not run; the 20-minute backend job limit is far below the measured suite runtime.

## INT-11 — Persistent activation on Acer (19 December 2026, Claude Code)

Authorized by the Product Owner; source `49728ef` (hosted Full CI `50449029763` passed). Only Acer `school_erp_dev`;
ASUS was not synchronized.

| Item | Result |
|---|---|
| Before | `0041`, 97 tables, 4 triggers, 55 permissions |
| Backup | 467,058 bytes, SHA-256 `776794290F76DFB63372B9F38130BF53CC3CF2B2C26015965BA48793E3EA3747`; restored into a disposable database with no differences |
| Sequence | provision, `alembic upgrade head`, provision; `alembic check` clean |
| After | `0042`, 138 tables, 4 triggers, 123 permissions, 1,058 declared write grants (none missing or extra); structure and privileges identical to the `INT-08` rehearsal |
| Data | No existing row lost; `alembic_version` changed; 68 permissions and 136 Tenant Super Admin grants added |
| Smoke | Platform Owner and Trust account: sign-in, workspaces, Student API and refusals passed; one sign-out failed (`RISK-012`) |
| `RISK-012` | Corrected, 332 affected tests passed in a disposable database; focused remediation accepted |

Not done: single-school account check; signed-in re-check of sign-out in the running application; hosted CI on the
correction; Student screens (none exist yet). Recovery uses the backup with Product Owner authorization, never
`alembic downgrade`. Backup and logs are outside Git in `D:\School-ERP-Verification-Evidence\INT-11`.
