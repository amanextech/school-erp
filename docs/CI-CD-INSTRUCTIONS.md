# CI/CD Instructions — mandatory development, testing and CI/CD policy

`GOV-CICD-001`, Product Owner, 25 December 2026. This is the **single authoritative CI/CD and developer-testing policy** for VEENAKSHARA. It applies to every agent and model (Claude Code, Antigravity and any future one), in every session and every worktree.

Read it **before** implementing functionality, writing or changing tests, preparing a commit, starting CI, or doing anything related to deployment. Sections 1 to 6 are required reading; section 7 is the failure register: read its index, then the entries that touch your change.

Related: [`AGENTS.md`](../AGENTS.md) (agent roles, Git authorization, running commands and reporting progress), [`CI-CD-FOUNDATION.md`](CI-CD-FOUNDATION.md) (how the workflows are built). Where those documents differ from this one on developer-testing scope or CI procedure, **this one governs**. It does not relax any security, Git, data or approval rule; where another rule is stricter, the stricter rule applies.

## 1. Preflight checklist (every assignment, before reporting completion)

**Writing or changing tests**

- [ ] Business dates come from `backend/tests/business_date.py::business_today()` or an explicitly controlled clock. Never `date.today()` or the host's "today". (`CIF-007`)
- [ ] Instants, session expiry and OTP expiry stay in UTC, or the database clock where the application uses it. (`CIF-007`, `CIF-004`)
- [ ] No outcome depends on host timezone, host date, random identifiers or execution order. Check a random `correlation_id` apart from the rest of a response. (`CIF-006`)
- [ ] Paths, separators, shell commands and line endings work on Windows and Linux. (`CIF-002`, `CIF-004`)
- [ ] Migration tests restore the expected head schema and environment, also when they fail.
- [ ] A test that changes a password, contact or other shared record has its own account or stack.
- [ ] Negative security assertions are not weakened.
- [ ] A new or renamed backend test file is listed in `infrastructure/ci-backend-shards.json` (`python infrastructure/ci_shards.py`).

**Changing the application**

- [ ] API route or schema: clients, fixtures, test harnesses (including sample identifiers for new path parameters and newly optional or required fields), operation counts, `web/tests/contract/openapi.json` (`python infrastructure/ci_contract.py`) and `docs/FOUNDATION-API-REFERENCE.md`. (`CIF-007`)
- [ ] Permission: catalogue, approved set, role templates, grant definitions, migration expectations and every count assertion. Search for the old number. (`CIF-003`)
- [ ] Function signature or error handling: search the tests for every caller and every expectation of the old behaviour. (`CIF-007`)
- [ ] Shared frontend client or error mapping: run the component specs that depend on it; server business messages must survive. (`CIF-005`)
- [ ] Dependency or toolchain: every pin agrees (manifest, lockfile, workflows, documents); installs stay frozen.
- [ ] Database: migration checksums of activated revisions unchanged, one Alembic head.

**Before closing**

- [ ] Section 7 entries relevant to the change reviewed.
- [ ] Testing time and any tests not run are reported.

## 2. Developer testing policy

1. **Scope.** Developer testing is limited to the new functionality, the directly affected test cases, and inexpensive static, lint, type-check and API contract verification.
2. **Needs explicit Product Owner approval:** full backend regression, several complete database test files, full local database shards, comprehensive browser regression.
3. **Known failures:** run the individual failed test cases, not whole files.
4. **Budget: 10 minutes of test and verification execution per assignment, cumulative.** It counts every run (including preflight and disposable environment setup), foreground or background. Several shorter runs do not get round it.
5. **More than 10 minutes** needs a reason, an estimated duration and explicit approval **before** the run. This includes verification another rule requires (for example the migration chain and drills in `ENGINEERING-STANDARDS.md` §6A): ask; do not skip it and do not run it silently.
6. **Independent assessments** may run broader verification when explicitly authorized.
7. **GitHub runs the comprehensive regression** (Full CI and Recovery CI). Do not repeat it locally.
8. **Disposable databases only** (`infrastructure/verify-environment.ps1`, `infrastructure/e2e-environment.ps1`). Never run automated tests against a persistent database, including `school_erp_dev`.
9. **The budget never justifies** weakening assertions, bypassing a security control, excluding a valid test or hiding a failure. If something cannot be verified, say so.
10. An interrupted or stopped run is not a successful verification.

## 3. CI execution procedure

Every release candidate follows this order. Each Git write (stage, commit, push) needs Product Owner authorization.

1. Confirm the approved source baseline (branch, local and remote commit).
2. Review the working tree; nothing unexplained goes in.
3. Run targeted preflight checks within the budget: `ci_shards.py`, `ci_contract.py`, the database-free tests, and the affected cases.
4. Review the applicable preventive controls (sections 1 and 7).
5. Verify migration integrity (activated files unchanged, one head) and compatibility with the database revision.
6. Check for credentials, secrets, personal data, backups and private evidence. **The repository is public.**
7. Stage, commit and push, as authorized.
8. Confirm local, tracking and live remote commits are the same.
9. Start Full CI and Recovery CI on that one commit: `gh workflow run full-ci.yml --ref main` and `gh workflow run recovery-ci.yml --ref main`. A push to `main` starts nothing by itself.
10. Monitor every job to completion.
11. Record each run's number, run ID, attempt, commit and result, whether it passed or failed.
12. On any failure, follow section 4.
13. Record final acceptance evidence against the exact verified commit.

First-attempt success is the target, never a reason to verify less. Do not change workflow success conditions, skip a required job without approval, or rerun a failed workflow to get a pass. Failed runs stay on record.

## 4. When CI fails (Fast, Full or Recovery)

1. **Record the failure in section 7 at once**, as `Open`, even if the cause is unknown.
2. **Do not start another CI run, or push again to a branch that triggers CI,** until the failure has been investigated and then corrected or explicitly dispositioned by the Product Owner, and the entry is updated. (`CIF-003` failed ten times in a row.)
3. Never rerun automatically. A later pass does not erase the failure.
4. Classify: application defect, test defect, infrastructure failure, environmental difference, or dependency vulnerability. Report an application defect before changing the product.
5. Group failures under one entry only where evidence shows one cause.
6. Fix, verify the failed cases, then run section 3.
7. Update the entry through to `Verified Closed`, and add or adjust a control in section 1.

**Every entry records:** (1) identifier `CIF-nnn`; (2) date; (3) workflow; (4) run number, run ID, attempt; (5) candidate commit; (6) failed jobs and tests; (7) observed error; (8) confirmed root cause; (9) why earlier verification missed it; (10) correction; (11) preventive control; (12) verification evidence; (13) remediation commit; (14) successful run; (15) status: `Open`, `Under Investigation`, `Corrected` or `Verified Closed`.

Rules for the register: every CI remediation assignment updates this document. An entry is never deleted. `Verified Closed` needs a successful CI run that exercised the previously failing step; without it the status is `Corrected` at most. Put no credentials, raw logs, personal data or database content here; refer to the run, commit or report. Reports outside the repository are under `D:\School-ERP\Reports\`. Commit register updates with the next authorized commit.

## 5. CD and deployment governance

**Current architecture.** GitHub Actions verifies only: Fast CI (pushes to `feature/**`), Full CI (pull requests to `main`, or by hand), Recovery CI (by hand). Workflows have `contents: read` and hold no deployment step or deployment credential. There is **no automatic deployment**, and this policy adds none.

| Environment | Purpose | Data and rules |
|---|---|---|
| Development | `school_erp_dev`, the one authoritative persistent development database | No automated tests. Migrations activated only with approval |
| Disposable testing | Created and removed per run, locally or in CI | Synthetic data only |
| UAT | Application prerequisites are described in [`UAT-APPLICATION-INTEGRATION.md`](UAT-APPLICATION-INTEGRATION.md) | Needs Product Owner approval before any deployment |
| Production | Not established | Needs explicit Product Owner authorization after acceptance, security, migration, backup and recovery, integration and operational readiness checks (`ARCHITECTURE-DECISIONS.md`) |

Rules for any deployment:

1. **Successful CI does not authorize deployment.** UAT and production each need explicit Product Owner approval.
2. Deploy only the approved candidate commit, after every applicable gate.
3. A persistent database migration needs its own authorization, a verified backup first and a restore plan.
4. Before release, check configuration, secrets (present and distinct per environment), database privileges and environment health.
5. After release, verify the deployment and keep a documented recovery procedure.
6. Any new deployment trigger or architecture change is a separate approved assignment.

## 6. Maintaining this document

This is the only CI/CD policy file. Other documents link here and do not copy its rules. Sections 1 to 6 stay short; history goes in section 7, detail in reports. Policy changes need Product Owner approval; adding register entries is part of any CI remediation.

## 7. CI failure and root-cause register

Built on 25 December 2026 from the complete GitHub Actions history available then: 16 failed runs (12 Fast CI, 4 Full CI, no Recovery CI), all attempt 1. Run links: `https://github.com/amanextech/school-erp/actions/runs/<run ID>`.

| ID | Date | Run(s) | Root cause | Status |
|---|---|---|---|---|
| `CIF-001` | 7 Dec | Fast #1 | Generated route types missing on a clean checkout | Verified Closed |
| `CIF-002` | 17 Dec | Fast #3 | Database settings empty under Linux `pwsh` | Verified Closed |
| `CIF-003` | 17–18 Dec | Fast #4–#13 | Stale permission count | Verified Closed |
| `CIF-004` | 19 Dec | Full #2 | Windows-only and timing assumptions, skipped opt-in tests | Verified Closed |
| `CIF-005` | 24 Dec | Full #4 | Business conflict messages replaced by a generic one | Verified Closed |
| `CIF-006` | 24 Dec | Full #6 | Random correlation ID matched a student ID | Verified Closed |
| `CIF-007` | 24 Dec | Full #8 | Host-clock business dates; stale test harness and expectation | Verified Closed |

### CIF-001 — Route types missing on a clean checkout
- **Run:** Fast CI #1, `47759558410`, attempt 1, commit `cd133c9`, 7 December 2026.
- **Failed:** Frontend Checks, TypeScript type check. `TS2304: Cannot find name 'LayoutProps'`.
- **Cause (CI configuration):** Next.js generates route and layout types; the workflow did not generate them before `tsc`.
- **Missed because:** a developer tree already held the generated files.
- **Correction:** `next typegen` before type checking (`10ca82a`).
- **Control:** reproduce type checks as a clean checkout would: `pnpm exec next typegen`, then `tsc`.
- **Verified:** Fast CI #2 (`47760073575`) and Full CI #1 (`47760285433`) passed on `10ca82a`.

### CIF-002 — Empty database settings on Linux
- **Run:** Fast CI #3, `49966090739`, attempt 1, commit `714d60f` (`feature/student-foundation`), 17 December 2026.
- **Failed:** Backend Checks, MariaDB verification. `DatabaseConfigError: Missing database configuration`.
- **Cause (environmental difference):** attributed to `pwsh` on .NET 9 leaving variables set but empty, which `uv --env-file` does not override. Recorded as unconfirmed at the time; hosted Linux database jobs have passed since the correction.
- **Missed because:** the scripts had run only under Windows PowerShell 5.1.
- **Correction:** the verification scripts remove the empty variables (`49728ef`).
- **Control:** infrastructure script changes must allow for `pwsh` on Linux; a Windows-only result is reported as such.
- **Verified:** Full CI #3 (`50449029763`) on `49728ef`.

### CIF-003 — Stale permission count, ten runs in a row
- **Runs:** Fast CI #4–#13, 17–18 December 2026, attempt 1 each, `feature/student-foundation`: `49980278990`, `49985354884`, `50009330382`, `50010305905`, `50026467443`, `50043267523`, `50048198083`, `50062945742`, `50083290697`, `50296282323`; commits `75ea9c3` to `b6798e0`.
- **Failed:** Backend Checks, `test_school_foundation_008_unit.py::test_permissions_unchanged_and_audit_subjects_registered`. The assertion expected 43 permissions; the catalogue had 53, rising to 111.
- **Cause (test defect):** a fixed count, not updated as Student permissions were added.
- **Missed because:** the database-free tests were not run before pushing, and pushes continued while CI was failing. The failure also stopped the database step from running.
- **Correction:** the count became a comparison with the named set in `backend/tests/approved_permissions.py` (`e167335`), which reached the branch with merge `62a1008`.
- **Control:** assert named sets rather than totals; run the database-free tests before pushing; investigate the first failure before any further push (section 4).
- **Verified:** Fast CI #14 (`50458728793`) and #15 (`50475100557`).

### CIF-004 — First hosted Full CI: platform and timing assumptions
- **Run:** Full CI #2, `50443848524`, attempt 1, commit `0e945cf`, 19 December 2026.
- **Failed:** Frontend (Vitest) and database jobs `application-1`, `application-2`, `application-3`, `migrations-privileges`.

| Part | Failure | Kind | Cause | Correction |
|---|---|---|---|---|
| F01 | Dev session launcher test | Test defect | Expected a `\` path separator | Accept either separator |
| F02 | Administrator recovery test | Test defect (timing) | Role dated by the database clock could be up to 1 s after the authorization mark | Date the fixture a minute earlier; safeguard unchanged |
| F03 | Turnstile tests skipped | CI infrastructure | Opt-in tests counted as skipped database tests | Deselect unless opted in |
| F04 | Link containment test | Test defect | Called `cmd` on Linux | Junction on Windows, symbolic link elsewhere |
| F05 | Recovery drill: dump "incomplete" | CI infrastructure (probable) | Last-line check failed under `pwsh` | Read the last line with .NET and compare sizes |

- **Missed because:** verification had been on Windows only, and the Vitest failure stopped the production build.
- **Control:** write for both platforms; never assume the database and application clocks agree to the second.
- **Remediation:** `49728ef`. **Verified:** Full CI #3 (`50449029763`); the recovery drill on Linux by Recovery CI #1 (`51501564268`). Detail: `CI-CD-FOUNDATION.md` §13.

### CIF-005 — Business messages replaced by a generic conflict message
- **Run:** Full CI #4, `51489382677`, attempt 1, commit `8cba938`, 24 December 2026.
- **Failed:** Frontend, Vitest component tests for academic structure, curriculum, progression, years and boards: each expected the server's reason and saw "This change conflicts with the current…".
- **Cause (application defect):** the shared web API client replaced the server's business conflict message.
- **Missed because:** there is no record that the dependent component specs were run before submission; the behaviour came from a shared client.
- **Correction:** the client preserves business messages; role test updated (`b49de14`).
- **Control:** a change to the shared client or error mapping runs the dependent component specs; never weaken a message assertion to fit.
- **Verified:** Full CI #5 (`51495947449`).

### CIF-006 — Random correlation ID in a privacy assertion
- **Run:** Full CI #6, `51568539805`, attempt 1, commit `3221484`, 24 December 2026.
- **Failed:** `application-4`, `test_student_reporting.py::test_government_identifiers_are_validated_masked_revealed_audited_and_corrected`.
- **Cause (test defect):** it asserted that a short student ID appeared nowhere in the response, which includes a random 32-character `correlation_id`.
- **Missed because:** it fails only by chance.
- **Correction (stricter):** check the correlation ID's format separately; the rest must equal the exact generic refusal (`fb962a4`).
- **Control:** remove and validate random fields before asserting non-disclosure.
- **Verified:** forced-collision run locally; Full CI #7 (`51575368088`). Report `CI-REMEDIATION-001`.

### CIF-007 — Business dates taken from the host clock
- **Run:** Full CI #8, `51649718517`, attempt 1, commit `9895498`, 24 December 2026, 19:06–19:31 UTC (after midnight in India). Recovery CI #4 passed.
- **Failed:** 42 tests across all six database shards.

| Part | Kind | Cause | Correction |
|---|---|---|---|
| A (most failures) | Test defect | "Today" from the UTC runner; the application uses the institution's timezone (`Asia/Kolkata` for test tenants) | Shared `business_today()` and a guard test |
| B | Test harness defect | Invitation body omitted `invited_email` (no longer schema-required); no sample ID for the new `case_number` routes | Send it; seed a recovery case |
| C | Test expectation | A database error is now answered with a generic 500, not raised to the test client | Assert the 500, no leaked text, no orphan file |

- **Missed because:** every local run was on an India-time host, where the host date is the business date.
- **Controls:** section 1: business-date helper (enforced by `test_sch027_fixture_clock.py`), harness review on route and schema changes, caller search on error-handling changes. To reproduce the date gap locally at any hour between 00:00 and 17:30 IST, run tests with `TZ=XXX+12`.
- **Remediation:** `4ec0abc`. **Verified:** Full CI #9 (`51715948491`) and Recovery CI #5 (`51715952246`). Those ran at 08:49 IST, when both dates agree; the midnight case is covered by the shifted-clock local run (49 passed) and the boundary tests. Report `AUTH-FINAL-CI-001`.

## 8. Related findings that did **not** fail a GitHub CI run

Found by preflight, local verification or assessment. Listed so their lessons are kept; they are not CI failures.

| Finding | How found | Correction | Lesson |
|---|---|---|---|
| Stale permission count (129→130), API operation count (631→655), old invitation-check signature | Preflight, 25 Dec | `a170ffe` | Section 1: counts and callers. Operation count also updated earlier in `4195002` |
| 28 test files in no CI shard | Local CI verification, 23 Dec | `5aa5bc4` | List new test files in a shard |
| Historical migration tests downgraded across `0044` and failed | Local, 23 Dec | `5aa5bc4` | Build old schemas by upgrading an empty database, not by downgrading activated revisions |
| `0053` rehearsal did not restore the head schema | Independent assessment | `f364d88` | Restore head in `finally` |
| Browser specs shared mutable passwords | Independent assessment | `f364d88` | Own account or stack per mutating spec |
| Assignment-period comparison outside the authorization clock | Local structural guard | `6517ad7` | Use `app/authz/clock.py` |
| Audit write failure could change a refusal; a secret carried in a connection URL escaped the reuse check | Authentication batch 2 assessment | `AUTH-BATCH-002-R1` | Keep negative tests for refusal auditing and for every form a secret can take |
| New endpoints needed contract-baseline entries | Authentication batches, local | Before commit | Update the contract and its baseline with the endpoint |
| `pnpm 12.8.1` advisory `GHSA-jg5c-8mvg-5wph` | Independent assessment | `f364d88` (`12.30.1`) | Audit and pin the toolchain consistently |

**Watch items (not failures):** `application-4` takes about 23–25 minutes of its 35-minute limit; the Python dependency scan (`pip-audit`) has not been run and is not in CI; no hosted run since `CIF-007` has crossed midnight India time.
