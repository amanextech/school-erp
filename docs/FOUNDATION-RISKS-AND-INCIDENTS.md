# School ERP — Foundation Technical Risks and Incident History

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Record policy:** Live risks and historical incidents are different. The historical INC-001 entry is preserved verbatim in its section; only add dated notes for later corrections. The component classifications below do not mean every intermittent historical test failure is explained.

## Current risk and incident summary (10 December 2026, extended 16 December 2026)

> **Reconciliation note — 17 December 2026 (`PRE-COMMIT-DOCUMENTATION-RECONCILIATION-0041`).** Three separate exercises were recorded that day: the independent School and Trust Foundation assessment (`54` activities; reported `0` confirmed defects and four workstream-level PASS recommendations; report not stored in the repository), `SIGNIN-VERIFY-0041` (disposable runtime sign-in verification, `15/15`) and the persistent activation of `0037`–`0041`. **None of them changes the status of any risk below.** `RISK-001`, `RISK-002` / `RISK-002-B`, `RISK-SF-001` and `RISK-SF-002` stay open or monitoring; zero confirmed defects is not evidence that an unexplained intermittent failure is fixed, and is not production acceptance. The targeted independent re-check of the two `0035` corrections is not resolved by the evidence on record.

| ID | Current disposition | Explanation |
|---|---|---|
| RISK-001 | OPEN — MONITORING | Sole-admin recovery intermittent conflict; root cause unknown, diagnostic instrumentation added. Later full runs passed (1,186 and 1,203); passing runs do not show the cause is gone. |
| RISK-002 (overall) | OPEN / MONITORING | Parent entry. Stays open while RISK-002-B is unexplained. |
| RISK-002-A | EXPLAINED — NOT AN ACTIVE DATABASE CORRUPTION DEFECT | MariaDB 11.8 handler error 123 (`HA_ERR_RECORD_CHANGED`) / SQL 1020 is expected snapshot-isolation contention, mapped to `ConcurrentUpdate`; no corruption was identified. |
| RISK-002-B | OPEN — MONITORING (17 December 2026: an intermittent Platform recovery test, `test_a02_11_restore_and_replace_recovery_execution`, is recorded here for investigation during Platform Administration development; one failure in an `899`-test run, passed alone and in sequence; not reopened now) | Intermittent authorization fixture failures: historical `AccessDenied campus.manage`, plus `AccessDenied support_grant.view` with empty tenant access in run `school-erp-verify-3c8e95da` (recorded by GIT-RECON-001). Root cause unconfirmed; no cross-tenant bypass demonstrated. `AUTH-BATCH-002` (24 December 2026): 200 concurrent `/auth/me` requests on a disposable database all returned `200`; this did not exercise the two authorization fixtures. `AUTH-BATCH-002-R1`: the two originally affected tests (`test_database_rejects_cross_tenant_assignment`, `test_a_grant_must_be_bounded`) passed once in a focused run; the intermittent failure was not reproduced, so the status is unchanged. Independent assessment: repeat both many times on fresh disposable databases, after migration tests in the same process, capturing the membership and grant diagnostics. |
| RISK-003 | RESOLVED for exposed invitation flow | First-admin appointment uses verified-email invitation; placeholder helpers remain internal only. |
| RISK-004 | CORRECTED — ACTIVE IN DEVELOPMENT | Authorization depended on the database clock (grants refused or revived after a step). Authorization clock, `0035`, activated on `school_erp_dev` 16 December 2026. Production time source not qualified. |
| RISK-005 | CORRECTED — INDEPENDENT RE-CHECK OUTSTANDING | Assessment finding F1 (unsynchronised witness, guard could fail open) and destructive `0035` downgrade. |
| RISK-006 | OPEN — LIMITATION | Recovery from activation failure relies on backups. |
| RISK-SF-001 / 002 | OPEN | Capacity and calendar source-of-truth overlap (below). |
| RISK-SF-006 | RESOLVED (18 December 2026, `SCH-FE-018-R1`; technically accepted) | Unit amendments of only effective dates or display order wrote no audit event. Corrected for levels, classes and sections; earlier unaudited amendments cannot be reconstructed. |
| RISK-SF-007 | RESOLVED (18 December 2026, `SCH-FE-011-R1`; PO acceptance pending) | Amending only a calendar entry's description or working-day flag wrote no audit event. Reproduced, then corrected; amendments made before the correction cannot be reconstructed. |
| RISK-SF-008 | RESOLVED (18 December 2026, `SCH-FE-013-R1` and `-R2`; PO acceptance pending) | Progression rules accepted identical rules, circular chains (including through an unspecified destination stream), streams on classes without streams and a destination stream on `GRADUATE`, and a class could drop streams that rules still named. All reproduced, then corrected. Rules saved earlier are not altered; drafts are revalidated at activation and conflicting active rules can be retired. |
| RISK-SF-009 | FIXED, acceptance pending (found and corrected 18 December 2026, `SCH-FE-024-R1`) | Subject group responses did not return members. They now carry `items` (ACTIVE memberships), and the Curriculum screen lists and removes them. No schema change. Evidence: `test_sch_fe_024_r1.py`, curriculum component and browser tests. |
| RISK-SF-010 | CLOSED (24 December 2026, Product Owner acceptance of `SCH-014`) | The delegated approval grant lifecycle that `SCH-014` depended on is implemented, active on `school_erp_dev` at `0051` and independently assessed (`SCH-014-INDEPENDENT-ASSESSMENT-001`); Full CI #7 (run `51575368088`: 3,034 Backend database tests and 1,157 Frontend tests passed) and Recovery CI #3 (run `51575373296`) both succeeded on attempt 1 on commit `fb962a4`. `required_steps != 1` remains fail-closed. No existing role on `school_erp_dev` received the permission added by `0051`. |
| RISK-RBAC-001 | OPEN — HISTORICAL MIGRATION LIMITATION (recorded 21 December 2026, `RBAC-ACCEPTANCE-002`) | Activated migration `0044` (`0044_rbac_role_templates_and_scope_split.py`) cannot be downgraded across `0044`: `downgrade()` deletes seeded `permission` rows before dropping `role_template_permission`, triggering `fk_role_template_perm_permission` (MariaDB error `1451`). Immutable; backup restoration is the approved recovery mechanism. |
| RISK-RBAC-002 | RESOLVED — ACTIVATED AT `0046` (updated 21 December 2026, `MIG-RBAC-003-R1`) | `MIG-RBAC-003` preflight discovered that `GENERAL_PERMISSION`/`ACTING_AUTHORITY` delegations could carry approval-governed permissions and satisfy `access.allows(...)` in `decide_approval_request()`, `approve_capacity_plan()`, and `reject_capacity_plan()`, and `RBAC-IMPL-003-R2-FINAL` closed the shared `students._scope.begin()` helper. Remediated via centralized `GOVERNED_APPROVAL_PERMISSIONS` + dynamic `ApprovalPolicyRule.approve_permission` grant-time guard and `Access.independent_allows()` / `independent_require()` runtime defense-in-depth. **Persistently activated on `school_erp_dev` at revision `0046`.** Cross-references `RISK-SF-010`. |
| RISK-RBAC-003 | RESOLVED in developer verification (22 December 2026, `RBAC-DB-BE-REMEDIATION-001`); independent acceptance pending | Authorization defects found by `RBAC-DB-BE-CLOSURE-ASSESSMENT-001`: non-administrators could create delegations; a permission holder could revoke another's; no School-membership or governing-Principal check; revoke routes not bound to kind or School; cross-School access reads; ineffective delegations shown as active. |
| RISK-RBAC-004 | OPEN — LIMITATION (22 December 2026) | One governing Principal per School (PO-17) is enforced by the service under the organization lock, with no database constraint. A direct database write could create a contradiction; acting authority then fails closed. |
| RISK-RBAC-005 | OPEN — ACCEPTANCE CONDITIONS (25 December 2026) | RBAC Frontend passed `RBAC-FE-INDEPENDENT-004` with documented deferrals. Outstanding before any activity is marked Completed: Full CI and Recovery CI (pending until development resumes on the other laptop) and Product Owner acceptance. Deferred: future modules (`CON-015`), phone icon rail (`CON-018`), transfer operation (Employee Management, `DEC-RBAC-FE-CLOSURE-001`), accessibility audit, campus/department delegation in a browser, live expiry transition, `CON-007`/`CON-009` failure tests. The invitation-dialog warning was checked under `RBAC-FE-FINAL-CLOSURE-001`, found wrong for a chosen School and corrected, as was a similar case in the role-assignment dialog; independent verification of both corrections is pending. Times are displayed in IST whatever the institution zone. Product Owner decision: membership suspension keeps sign-in sessions; access is refused per request. |
| INC-001 | Historical incident, damage review closed; preventive guards implemented | Unauthorized schema migration on persistent `school_erp_test` from reported 0005 to 0019; no prior backup to prove original content. |
| OBS-FC002-01 | RECORDED — FIXED IN SCOPE | (FOUNDATION-CLOSURE-002) Playwright failure "error-context" snapshots include typed field values, so an early iteration report held a synthetic per-run password. Those iteration reports were deleted; Playwright per-test output now goes to the run's work directory (deleted at teardown) and the harness fails the run if any test password appears in the kept report or server logs. No real credential was involved. |
| OBS-FC002-02 | RECORDED — FIXED IN SCOPE | (FOUNDATION-CLOSURE-002) Windows PowerShell pipes a UTF-8 byte-order mark into native stdin; `activate-owner --password-stdin` stored it as an invisible first password character. Stdin is now decoded as `utf-8-sig`; unit tests added. Interactive (prompt) use was never affected. |

**Evidence caution:** FOUNDATION-RCA-002 reported 1,203 passing backend tests including safeguards. GIT-AUDIT-001 questioned the provenance because it relied on earlier Claude verification timestamps.

**Reconciliation note — 10 December 2026 (GIT-RECON-001):** the retained Antigravity log for run `school-erp-verify-7a1fdff0` shows the repository harness `infrastructure/verify-environment.ps1` (full suite, default `pytest -q`) starting at 03:48:15 UTC, after the last RCA-002 source edit (03:45:41 UTC). It records `0020 (head)`, a clean `alembic check`, 72 table grants, **1203 passed**, backup/restore, in-place recovery, restart persistence and damaged-backup rejection. No outstanding file changed after that run until the GIT-FINAL-FIX-001 corrections, which removed one stray test decorator and edited documentation only. Limitation: no content hashes were recorded; the conclusion rests on the session transcript, file times and the absence of later edits. Hosted CI has not run this code.

---

**FOUNDATION-CLOSURE-002 note (10 December 2026, Claude):** the first full disposable backend run of this assignment (`school-erp-verify-e2730480`) logged MariaDB `Got error 123 when reading table ... user_invitation` four times (RISK-002-A pattern) with no related test failure; its 3 failures were expected consequences of this assignment's new route and activation gate and were fixed in the tests. RISK-001 and RISK-002-B were neither reproduced nor explained by this work and remain **OPEN — MONITORING**; passing runs are not evidence that they are fixed.

**FOUNDATION-CLOSURE-002-ACCEPT note (10 December 2026, Claude):** full run `school-erp-verify-d4a71ec1` logged error 123 on `user_invitation` four times with no related test failure (RISK-002-A pattern); the final run `school-erp-verify-da71a059` logged none and passed `1,242/1,242`. RISK-001 and RISK-002-B remain **OPEN — MONITORING**.

**REL-001 (PRE-COMMIT-HEALTH-001, 11 December 2026, Claude):** the intermittent `GET /auth/me` `409` observed in Group C is **reproduced and fixed**. Cause (evidence, disposable database): `lookup_valid_session` read the session with a snapshot read and then updated `last_activity_at` in the same transaction; under REPEATABLE READ with `innodb_snapshot_isolation`, a concurrent request that committed the same once-a-minute touch first made the update fail with MariaDB **1020** → `ConcurrentUpdate` → `409`. Baseline with the touch due: **44/72** concurrent validations and **42/72** concurrent `/auth/me` requests failed (all 1020/409). Fix: validation is a pure read; the touch runs in its own short transaction and is skipped (no retry, logged at info) when a concurrent touch or revocation wins; the guarded update cannot revive a revoked session. After: **72/72** valid, **72/72** HTTP 200; revocation, idle expiry, unauthenticated refusal and sign-out racing reads verified (`tests/test_session_concurrency_rel001.py`). Contributing frontend cause: `useResource` sent every mount request twice under React Strict Mode (development), creating the simultaneous pair; it now reuses the in-flight mount request (requests per load halved). The single `500` seen in Group C was **not reproduced** (all 72 failures were 1020/409); its traceback exists only in that backend console. RISK-002-A pattern is now handled on the session path; **RISK-002 stays OPEN — MONITORING** for RISK-002-B and the unconfirmed 500.

**Observation (GROUP-C-PLATFORM-OPERATIONS-001, 11 December 2026):** during the browser walkthrough two concurrent `GET /auth/me` requests (development double render) returned `409 CONFLICT` "The data was busy" once and `500` once; the session gate then showed its error page until "Try again". The session `touch` in `lookup_valid_session` updates `auth_session.last_activity_at`, so simultaneous reads can contend (RISK-002-A pattern → `409`); the `500` means a database error escaped the `RETRYABLE` mapping, but the traceback was only on the developer's backend console and was not captured. 18 further parallel reads returned `200`. Not caused by this assignment (no change to `/auth/me` or session handling); cause of the `500` **unconfirmed**; recorded under RISK-002 **OPEN — MONITORING** for backend follow-up.

**PRIVACY-LEGAL-001-BE note (11 December 2026, Claude):** the SECURITY-FOUNDATION-001 observation that `POST /organizations/{id}/role-assignments` returned `409` for the Super Administrator role (and `404` for an unknown assignment on revoke) **before** checking `role.assign` is **FIXED**: the permission is now checked first, so an unauthorized member gets `403` regardless of the role or assignment id, while an authorized administrator still gets `409`. Negative tests: `test_privacy_legal_001.py::test_role_assignment_refusals_do_not_reveal_the_protected_role`. RISK-001 and RISK-002-B were not affected and remain **OPEN — MONITORING**.

**`FOUNDATION-REGRESSION-REMEDIATION-001` note (14 December 2026):** In the historical full Backend run (`1,647 passed, 13 failed, 0 skipped`) and subsequent focused runs (`311/311` across 5 files; `26/26` in `test_sole_admin_recovery.py` at `0025`), `RISK-001` and `RISK-002-B` did not fail intermittently. Consistent with the record policy, passing runs do **not** close historical unexplained intermittent failures: **`RISK-001`** and **`RISK-002-B`** remain **OPEN — MONITORING**. `RISK-002-A` (`Got error 123 when reading table ... user_invitation` logged under `innodb_snapshot_isolation` concurrency) remains **EXPLAINED — NOT AN ACTIVE DATABASE CORRUPTION DEFECT**. All disposable Docker resources were cleaned up (`0` remaining).

## Part I — Technical risk register (preserved source)

## Foundation Technical Risks

**Status:** living register. Created during FRONTEND-FOUNDATION-001 because no technical-risk
register existed. Entries are **unresolved** unless a row says otherwise with evidence.
Nothing here is an approved product decision.

| ID | Area | Status | Raised |
|----|------|--------|--------|
| RISK-001 | Backend verification: intermittent sole-admin recovery failure | OPEN — MONITORING, root cause not established (diagnostics added in RCA-002) | FOUNDATION-FIX-001 |
| RISK-002 | Intermittent anomalies in backend database verification (parent of A and B) | OPEN / MONITORING | FOUNDATION-FIX-001 |
| RISK-002-A | MariaDB error 123 in concurrency tests | EXPLAINED — NOT AN ACTIVE DATABASE CORRUPTION DEFECT (expected `HA_ERR_RECORD_CHANGED` / SQL `1020`, RCA-001/002; recorded as RESOLVED in RCA-002, reclassified 10 December 2026) | FOUNDATION-FIX-001 |
| RISK-002-B | Intermittent authorization fixture failures (`AccessDenied campus.manage`; `AccessDenied support_grant.view`) | OPEN — MONITORING, root cause not established (diagnostics + pool isolation added in RCA-002) | FOUNDATION-FIX-001 |
| RISK-003 | Appointed administrator/invitee who self-registers gets a separate, access-less account | RESOLVED (FOUNDATION-FIX-002, with evidence below) | FOUNDATION-CLOSURE-001 |

---

### RISK-001 — Intermittent failure in the sole-admin recovery audit test

- **Test:** `test_sole_admin_recovery::test_no_case_unless_everything_is_recorded[platform_audit_event…]`
- **Observation:** failed intermittently in earlier verification runs. It passed in the final
  full run of that period (1168 passed, 0 failed, 0 skipped).
- **Later passing evidence (recorded 10 December 2026):** full disposable verification
  `school-erp-verify-7e7aed93` (FOUNDATION-UI-REGRESSION-001): 1,186 passed, 0 failed, 0 skipped;
  FOUNDATION-RCA-002 full verification `school-erp-verify-7a1fdff0`: 1,203 passed, 0 failed,
  0 skipped. These are passing runs only; the historical failure has not been reproduced.
- **Root cause:** **not established.** No fix is claimed. A single passing run does not show
  that the cause is gone.
- **Why it matters:** the test asserts that a recovery case cannot exist unless every required
  audit record exists. An intermittent failure could mean a real ordering or atomicity gap in
  audit recording, or could be a test-harness artefact. Which one is unknown.
- **Next step (not yet done):** reproduce in isolation with repeated runs and capture the
  failing parametrisation, database state and timing.
- **RCA-001 / RCA-002 update (2026-12-10):** Independent investigation found no race or ordering
  defect in `app/platform/recovery.py` (`_suspended_administrator` runs before `platform_audit_event`
  inserts). No historical traceback was preserved. Test-only diagnostics (`_recovery_diagnostics`
  in `backend/tests/test_sole_admin_recovery.py`) now capture suspension, membership, role
  assignment, `UTC_TIMESTAMP(6)`, and connection state on any unexpected `Conflict`. Remains
  **OPEN** until reproduced.
- **Status: OPEN — MONITORING.** Nothing has been fixed; the diagnostics only make a recurrence
  explainable.
- **Decision requested:** none yet. Do not mark resolved until reproduced and explained.

### RISK-002 — Intermittent anomalies in backend database verification (parent entry)

- **Status: OPEN / MONITORING.** Groups two distinct findings recorded during FOUNDATION-FIX-001
  and later runs. The parent stays open while any child is unexplained.
- **RISK-002-A:** explained (below); not an active database corruption defect.
- **RISK-002-B:** open (below); root cause unconfirmed.

### RISK-002-A — MariaDB `Got error 123 when reading table` in concurrency tests (EXPLAINED)

- **Observation:** `Got error 123 when reading table './school_erp_test/organization'` (17 entries
  in `school-erp-iter-sec002-db`) and `'./school_erp_test/user_invitation'` (4 entries in
  `school-erp-verify-7e7aed93`) appeared in MariaDB logs during passing runs.
- **Root cause (confirmed in RCA-001 / RCA-002):** `perror 123` in MariaDB 11.8.10 is handler
  error `HA_ERR_RECORD_CHANGED` ("Someone has changed the row since it was read"), which maps to
  SQL error `1020` under `innodb_snapshot_isolation = ON` when `race(...)` concurrency tests run
  concurrent `SELECT ... FOR UPDATE` on `organization` or `user_invitation`. `service_transaction`
  catches `1020` and converts it to `ConcurrentUpdate` (`RETRYABLE = {1020, 1205, 1213}`). Zero
  storage/engine corruption was found, and `school-erp-mariadb` logged zero `error 123` entries.
- **Status: RESOLVED as expected concurrency contention (not a database or storage defect).**
- **Reclassification — 10 December 2026 (GIT-FINAL-FIX-001):** classification is
  **EXPLAINED — NOT AN ACTIVE DATABASE CORRUPTION DEFECT**. The explanation above stands; the
  wording records that the log entry is expected under snapshot isolation rather than a fixed
  defect. Two further entries on `user_invitation` appeared in run `school-erp-verify-3c8e95da`,
  consistent with the same explanation.

### RISK-002-B — Cross-tenant assignment test: `AccessDenied campus.manage` at fixture setup (OPEN)

- **Test:** `test_org_isolation::test_database_rejects_cross_tenant_assignment[b-a-a]`
- **Observation:** `AccessDenied campus.manage` raised while setting up the `world` fixture in an
  earlier `FOUNDATION-FIX-001` run, not by the behaviour under test. No traceback was preserved.
- **Security assessment (RCA-001 / RCA-002):** Code inspection of `app/authz/access.py` and
  `test_org_isolation.py` confirmed **no cross-tenant authorization bypass** exists.
- **Mitigation & diagnostics (RCA-002):** `fresh_pools` in `backend/tests/test_db_migrations.py`
  was made `autouse` for all tests requesting `migrator_engine` (disposing `app_engine` and
  `authority_engine` before and after DDL rebuilds, unrelated to `error 123`), and
  `_campus_permission_diagnostics` in `backend/tests/test_org_isolation.py` now captures
  non-sensitive membership, role assignment, `campus.manage` grant, and connection state if
  fixture setup unexpectedly raises `AccessDenied`.
- **Leftover for inspection:** Docker volume `school-erp-verify-0c8e1fe5-data`, from an
  earlier verification run that did not clean up, was found on 10 December 2026 and remains
  untouched for separate Product Owner disposition.
- **Additional failure (found in GIT-RECON-001, recorded 10 December 2026):**
  `test_access_support::test_a_grant_must_be_bounded[actions2]` failed in the first full
  FOUNDATION-RCA-002 run, `school-erp-verify-3c8e95da`, with
  `AccessDenied: Not permitted: support_grant.view.` raised by `list_support_grants`; the
  freshly appointed tenant administrator resolved to `Access(tenant=frozenset(), schools={})`,
  i.e. no permissions at all. Same symptom family as `campus.manage`: an administrator who
  should hold permissions is denied. The run's log is retained outside the repository in the
  Antigravity session record (`%USERPROFILE%\.gemini\antigravity\brain\a158f12f-…\.system_generated\tasks\task-195.log`).
  The two other failures in that run had separate, fixed causes (the CLI guard refused the
  bootstrap test; a misplaced test decorator caused two setup errors). The later focused run
  `school-erp-verify-317ae4c1` (112 passed) and full run `school-erp-verify-7a1fdff0`
  (1,203 passed) did not reproduce it.
- **Hypothesis, not a finding:** a database snapshot/timing effect (for example a non-locking
  read under REPEATABLE READ not seeing a just-committed role assignment) may be investigated.
  It has not been demonstrated.
- **Security assessment:** both observed failures are denials of access the administrator
  should have had. No cross-tenant authorization bypass has been demonstrated.
- **Status: OPEN — MONITORING.** Root cause unconfirmed.
- **Decision requested:** none yet. Do not mark resolved until reproduced and explained.

---

### RISK-003 — Appointed email and self-registered account are different accounts

- **Observed (real FastAPI + disposable MariaDB, browser):** a platform owner appointed `admin1@…` as first Super Administrator. That created a placeholder `user_account` (id 3) holding the membership, with no verified contact. The person then registered with the same email through the normal email-OTP flow and got a **new** account (id 4) with no membership. Signing in showed "No Trusts to show". Nothing linked the two accounts.
- **Why it matters:** an appointed first administrator (and any invited staff member who registers first) cannot reach their access by self-registration. The authz service comment defers cross-account linking and consent to Milestone 1B.
- **Root cause:** `appoint_first_administrator` (and the service helper `new_member`) created an *unverified placeholder* `user_account`, the membership and the admin role assignment up front. Registration never looks for or adopts a placeholder: it creates a second account for the verified address. Invitation tokens are never delivered, so token acceptance could not rescue it.
- **Resolution (FOUNDATION-FIX-002, migration 0020):** an appointment is now a verified-email **invitation** and creates no account, membership or role. The person registers (or already has an account) and the verified account accepts it by id (`GET /invitations/mine`, `POST /invitations/{id}/accept`). Acceptance requires the caller's *verified* email to equal the invited email, an active non-suspended account, not a platform operator, and an active Trust. One global account, no merge, no transfer.
- **Evidence:** `backend/tests/test_foundation_fix_002.py` (17 tests: appointment→registration, registration→appointment, multi-Trust, unverified/other-account/stranger refused, expired/revoked/repeated, concurrent acceptance, deactivated/suspended, cross-tenant, audit without email, HTTP session/CSRF) plus the existing suites updated to the invitation flow, and browser journeys on the disposable stack (see the FIX-002 completion report).
- **Residual (documented, not part of this fix):** `authz.add_member`/`new_member` still create placeholder accounts. They are service-level only, not exposed by any HTTP route, and used by test fixtures; they must not be exposed without the same invitation linking. Appointment does not validate that the domain can register (e.g. `.test`).
- **Status: RESOLVED for the appointment/invitation paths exposed by the API.**

### Handling rules

- Do not rerun the whole backend verification merely to close these entries.
- Do not weaken or skip the tests involved to obtain a green run.
- Any entry changes to *resolved* only with a reproduction, a stated cause and evidence.

### `INDEPENDENT-AUTHORITY-REMEDIATION-001` (`R1`/`R2`) — Assessment Disposition (15 December 2026)

- **Closed in DB & Backend (`322/322` + `33/33` overlapping disposable MariaDB `0027` runs; persistent `school_erp_dev` activated at `0027` under `R2`):** `F-01` (approval & support-grant workspace isolation), `F-02` (workspace docstring), `F-03` (`CHOICE` mandatory context selection), `F-04` (`CampusAdministrator` durable/non-self/admin-list safeguards), `F-05` (`assign_campus` `FOR UPDATE` Campus locking + invisible-Campus refusal), `F-06` (`revoke_assignment` `school_filter` `None` vs `frozenset()`), `F-07` (`FOUNDATION-API-REFERENCE.md` schema alignment), `F-09` (`set_membership_status` TENANT-only), `F-10` (DB `UTC_NOW` timezone consistency), `F-11` (`0027` `uq_auth_session_user_id`, `fk_workspace_context_user_session`, `ix_workspace_context_status_expires`; School-owned role assignment scope remains application-enforced in `authz/service.py` & `members.py` without a DB constraint, and all future assignment mutation paths must use those safeguards), `F-12` (atomic `update_role_bundle` + strict `revoke_governing_principal_for_user`), and `F-13` (active-only `PlatformOperator` workspace entry).
- **Deferred by approved scope:** `F-08` (Frontend workspace/UI integration & `web/tests/contract/openapi.json` sync — assigned to Claude Code), School-level privacy design, permanent School closure, and future module permissions.
- **Pending Product Owner decision:** Governing Principal cardinality (`F-11` — whether to enforce one active governing Principal per School).

### `PRODUCT-SCOPE-REVISION-001` — Open acceptance concerns for the expanded Foundation (15 December 2026)

These are **OPEN technical acceptance concerns** raised by the independent `FOUNDATION-GAP-ASSESSMENT-001`. They are not defects confirmed in accepted code. They must be resolved before final acceptance of the affected implementation.

- **`RISK-SF-001` — Capacity source-of-truth overlap (OPEN).** The candidate `0029` `school_setting` key `default_section_capacity`, the accepted `0028` `academic_section.capacity`, and future annual capacity plans (`SCH-026`) could become competing capacity authorities. Recommended separation is recorded in [ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md#school-foundation-005--candidate-school-foundation-completion-15-december-2026). Precedence depends on Product Owner decision `G-6`.
- **`RISK-SF-002` — Working-pattern and calendar source-of-truth overlap (OPEN).** The candidate `0029` settings `working_days`, `day_start_time` and `day_end_time`, the unvalidated free-form `academic_year.calendar_settings_json` (`0028`), future working patterns and shifts (`SCH-027`), and calendar entries could become competing authorities. Free-form calendar settings must not become an independent authority. *Update 17 December 2026 (candidate `0036`):* reserved-key validation is now recursive and case-insensitive, draft-year entries no longer affect resolution, and historical records are explicit; acceptance of the reconciliation is outstanding, so the risk stays OPEN.
- **`RISK-SF-003` — `SCH-015` partial scope: RESOLVED (15 December 2026, `SCHOOL-FOUNDATION-005-R1`).**
  - **Cause:** previously issued School workspace contexts kept inherited mutating permissions after their School became inactive.
  - **Fix:** corrected in `backend/app/authz/access.py`, with tests in `backend/tests/test_school_foundation_005.py`.
  - **Evidence:** focused disposable `4/0/0` (`school-erp-verify-68c65d3d`); the Technical Architect accepted the `SCH-015` technical closure.
  - **Still open:** School-level privacy-request ownership and permanent School closure remain separately deferred capabilities, with open product and legal design. `RISK-SF-001` and `RISK-SF-002` stay open.
- **`RISK-SF-004` — No durable job infrastructure (OPEN dependency).** No durable job framework exists in source (`OPS-003` pending). Document expiry and renewal reminders and asynchronous imports (`SCH-029`, `TRUST-017`, `SCH-034`) must either work without it or bring `OPS-003` forward under separate authorization. Do not assume it exists.
- **`RISK-SF-005` — Accumulated candidate migration chain (OPEN, managed by `MIG-01`–`MIG-05`).** Holding `0029` and later School Foundation candidates until Stage 6 increases the size of the eventual persistent activation. MariaDB DDL is not transactional, so a mid-chain failure can leave an intermediate state. Mitigations: individual traceable revisions; complete-chain disposable verification for every batch; full populated-chain rehearsal; verified and restored pre-migration backup; sequential controlled execution; backup-based recovery ([ENGINEERING-STANDARDS.md §6A.5](ENGINEERING-STANDARDS.md#6a5-controlled-recovery)). The application must never run against `school_erp_dev` at an incompatible revision.
- **Verification-environment observation (process).** Repeated HTTP `503` responses from the AI model provider during agent sessions are a provider or tooling availability condition. They are not application test failures and must never be recorded as product defects or passing evidence. They must not trigger a blind relaunch of verification processes that are already running (see [ENGINEERING-STANDARDS.md](ENGINEERING-STANDARDS.md) §6).

---

### 16 December 2026 — updates

**RISK-002 / 002-B.** `AUTHORIZATION-INTERMITTENT-DEFECT-001` reproduced and fixed an application defect: a new grant looked not yet started after a backward clock step (the Docker VM kernel log shows steps). The link to the historical fixture failures is **inferred, not observed**. A full run of that day also failed once, in `test_access_escalation`, with the same shape. **RISK-001 and RISK-002 / 002-B stay OPEN — MONITORING.**

**RISK-004 — Authorization clock (candidate).** The narrow open-ended workaround was replaced by the clock design. Residual: production `chrony` never tested live; development mode protects against backward steps only; platform support grants and delegation timestamp comparisons (read in code, untested) still rely on the database clock.

**RISK-005 — Witness and downgrade (corrected).** Found by source inspection in `INDEPENDENT-SF-MILESTONE-0035`, reproduced before correction (106 write errors with 16 threads). Evidence: `WITNESS-DOWNGRADE-CORRECTION-0035`. The implementer wrote the original code and the fix, so it is **not closed** until re-checked.

**RISK-006 — Recovery limits.** `0026` (activated) cannot be downgraded: it fails with error 1553 and leaves `campus_administrator` altered. `0029`–`0034` multi-step downgrades can stop part-way; `0035` refuses once used. Restore from backup is the tested recovery ([ENGINEERING-STANDARDS.md](ENGINEERING-STANDARDS.md) §6A.8). Untested: restore onto a server lacking the migrator account.

**RISK-SF-001 / 002 / 005.** Still OPEN. Candidate implementations of capacity plans, patterns and shifts exist; the ownership and precedence decisions (`G-6`) are not recorded. The accumulated chain is now `0029`–`0035`.

**Verification limit.** No full Backend suite has run on the final source (last: `2,041` passed before later changes).

---

**Activation (16 December 2026).** `0029`–`0035` were applied to `school_erp_dev` under `MIG-EXCEPTION-0035`; earlier "candidate" wording in this section predates it. `RISK-005` stays open for re-check, `RISK-SF-001`/`002` stay open, and `RISK-006` now applies to the development database: `0035` refuses downgrade, so recovery is restore from backup.

---

**RISK-007 — Integration not yet qualified (18 December 2026, open).** The `0041` + `0989` merge (`0042`) was unqualified when recorded; see the INT-08 note below. It is not activated on any persistent database. Downgrading through the merge unwinds both chains. See [INTEGRATION-FOUNDATION-BASELINE.md](completed-work/INTEGRATION-FOUNDATION-BASELINE.md).

**INT-08 / INT-08-R1 (18 December 2026).** The `0042` chain was rehearsed on disposable copies of the `0035`, `0041` and `0989` databases; none held Student, guardian, consent or document rows. Before any persistent activation:

1. Run the integrated provisioning **before** migrating (without it `0040` fails with `TRIGGER command denied` and leaves the database half-migrated) and **again after**.
2. **Never roll back by downgrade.** A refused downgrade stops partway after removing later objects. Restore the verified backup.

**RISK-009 — Hosted CI has not yet passed on the integrated source (19 December 2026, open).** Run `50443848524` on `0e945cf` failed on five findings, corrected locally in `INT-09-C-R1` ([`CI-CD-FOUNDATION.md` §13](CI-CD-FOUNDATION.md)). Pending: a passing hosted Full CI; Recovery CI on Linux, including the dump check (`CI-F05`, cause probable, not proven); the frontend production build on Linux.

**RISK-008 — Database-wide read for runtime accounts (open).** The application and authority accounts hold `SELECT` on the whole database, including `student_government_identifier` and `student_sensitive_detail`. Privacy for these rests on application authorization; changing the account design needs separate approval.

**Open Product Owner decisions:** retiring academic entities that have active enrollments; historical non-IST institutional configurations; which progression rule applies when several match; raising the Frontend uncovered-operation baseline from 122 to 284.

### `RISK-010` — Account screens lose typed input and success messages while the workspace shell settles (19 December 2026, CORRECTED — accepted by the Product Owner)

- **Finding:** `web/src/components/dashboard/workspace-host.tsx` draws page content in a loading shell, then redraws it in a different shell (and re-keys it when the workspace context arrives). The page is rebuilt, so anything typed or shown before that is lost.
- **Proof:** a temporary probe held `/auth/me`, typed a current password, released it, and found the field empty.
- **Effect:** `auth.spec.ts` password change fails with the `seed-workspaces` stack and passes without it (timing); `phase4-security` data-rights submission saves the request but shows no confirmation. `trust-acceptance` AC-10 failed once and passed on rerun; that it has the same cause is not established.
- **Impact:** usability and test reliability. No data or authorization failure was observed.
- **Correction (`INT-09-R2`, authorized 19 December 2026):** page content is mounted only once the person is known, and is kept when the first workspace arrives. A change or withdrawal of workspace, a change of person and sign-out still discard it. Separately, the sign-in form now notices the signed-out marker even when it arrives after the form is on screen.
- **Evidence:** `web/e2e/lifecycle.spec.ts` failed 5/5 before and passed 5/5 after; `web/tests/components/workspace-host.test.tsx` 6/6; `auth` passes on the `seed-workspaces` stack. The single `trust-acceptance` AC-10 failure matches the sign-out race reproduced here, but was not itself captured.

### `RISK-011` — Sign-out refused as "The data was busy" (19 December 2026, CORRECTED — accepted by the Product Owner)

- **Cause (confirmed):** MariaDB deadlock, error 1213. Workspace selection locked the session's `workspace_context` rows and then needed the `auth_session` row for its insert; sign-out locked `auth_session` and then updated those context rows. The same selection path could also issue a context for a session already revoked (unusable, because every use re-checks the session).
- **Correction (`INT-09-R3`):** `select_workspace_context` locks the active `auth_session` row first and refuses a revoked one (`backend/app/authz/workspaces.py`). No retry, isolation, schema or grant change.
- **Evidence:** `backend/tests/test_signout_concurrency_risk011.py` reproduced 1213 and the revoked-session context before the fix (2 of 3 failed), 3/3 after; 44 session and workspace tests passed; `dashboard-workspaces` passed twice.

### `RISK-012` — Request fails with a server error when it is the one that records session activity (19 December 2026, CORRECTED — focused remediation accepted by the Product Owner)

- **Found:** `INT-11` signed-in smoke checks: a Trust account's sign-out returned HTTP 500 and the session stayed signed in; an immediate retry succeeded. Separate from `RISK-011` (a database deadlock).
- **Cause (confirmed):** after `_touch_session` committed, `found.last_activity_at = now` changed a loaded object, which autobegins a new transaction on the request's authority session. The route's `service_transaction` then raised `RuntimeError`. It happened only on a request at least `touch_interval` (1 minute) after the last recorded activity. The line dates from commit `1cd7a03` (11 December); database activation did not cause it.
- **Why tests missed it:** test sessions are new, and the test client fetches a CSRF token first, which records the activity before the request under test.
- **Correction:** `set_committed_value` updates the loaded object without opening a transaction (`backend/app/authn/service.py`). The recorded value, the idle and absolute expiry checks and authorization are unchanged.
- **Evidence:** `backend/tests/test_session_activity_touch_risk012.py`: 4 of 5 failed before the fix (direct lookup, sign-out, workspace selection, session revocation), 5/5 after. The affected authentication, session and workspace tests, including `RISK-011`, passed: 332 in a disposable database. The new test is in CI shard `application-5`; the partition guard passes (119 files). Not yet run by hosted CI, and sign-out was not re-checked in the running application.

### `RISK-SF-015` *(formerly duplicate `RISK-SF-010`, renumbered 20 December 2026 under `RBAC-IMPL-001`)* — School compliance records: operations missing from the Backend (19 December 2026, OPEN: residual items only)

> **Identifier Note (`RBAC-IMPL-001`):** Renumbered from `RISK-SF-010` to `RISK-SF-015` to eliminate a duplicate risk ID. `RISK-SF-010` remains exclusively assigned to the `SCH-014` delegated approval grant lifecycle dependency (summary table above).

- **Found:** `SCH-FE-021-022-029`, building the screens against the current API.
- **Gaps:** no removal of affiliation evidence links; no School document metadata correction; no configurable document requirements; no reminder delivery; identifier values returned unmasked to `school_regulatory.view` holders.
- **Effect:** `SCH-029` is partial; a mistaken evidence link stays on record; a mistaken document detail needs a new record.
- **Handling:** Product Owner to build or defer. The Frontend offers no substitute.
- **Update, 19 December 2026 (`SCH-FE-021-022-029-R1`):** removal, correction, requirements and masking are implemented and focused-verified in the working tree (`DEC-COMP-001`–`006`). Reminder delivery is an approved deferral (`DEC-COMP-003`, depends on `OPS-003`), not a defect. **Remains OPEN** until migration `0043` is reviewed and activated and the work is accepted.
- **Activation coupling:** this code reads new columns of `institutional_document_link`, so it must not run against a database at `0042`: affiliation, committee and Trust document links would fail. Migrate and apply the grants together with the code.
- **Update (`SCH-FE-021-022-029-R2`):** institutional identifier reads (School profile, regulatory profile, Trust legal entity) depend on `0043` too, so a controlled service stop is required ([runbook](MIGRATION-0043-ACTIVATION-RUNBOOK.md)). Two duplicate-link races were reproduced and fixed. Remains OPEN: independent review, activation and acceptance outstanding.
- **Observed, not changed (Product Owner to decide):** Trust documents have no verification operation; a committee appointment accepts the same document twice; `TAX_80G`, `TAX_12A`, `FCRA_REG_NO` and `CSR1_REG_NO` identifiers are not masked (outside the approved list).
- **Correction (`SCH-FE-021-022-029-R3`):** the `R2` note that production scanning is not enforced was **wrong**. Production and staging enforce it (fail-closed: uploads are refused without a scanner and only `CLEAN` content is used). Development and test accept `UNSCANNED`, labelled as such. **No scanner adapter and no production document storage provider exist**, so documents cannot be uploaded in a strict environment until both are provisioned; this is not production readiness. An unset `SCHOOL_ERP_ENV` means development, so every deployment must set it.
- **Fixed (`R3`):** duplicate committee appointment evidence (the `R2` item above), and requirement evidence linking accepted an unscanned file where scanning is enforced (it could not satisfy the requirement).
- **Open for the Product Owner (`R3`):** whether `TAX_80G`, `TAX_12A`, `FCRA_REG_NO` and `CSR1_REG_NO` are public or sensitive. In particular, confirm from a real certificate whether an 80G or 12A registration number contains the holder's PAN: if it does, showing it unmasked discloses the PAN. Not verified from public sources.

- **Update (`MIG-SCH-0043-001`, 19 December 2026):** `0043` and its grants are activated on `school_erp_dev` and verified ([runbook §7](MIGRATION-0043-ACTIVATION-RUNBOOK.md)), so the activation coupling and the "not activated" notes above are closed. **Remaining:** Product Owner acceptance; reminder delivery (approved deferral); the identifier classification question; no production scanner or storage provider; no Trust document verification operation. Affiliation and committee evidence have not been exercised against persistent data.

### `RISK-SF-011` — Default Principal role lacks the School governance, branding and document permissions (20 December 2026, OPEN: deferred to the RBAC initiative)

- **Found:** `SCH-FE-028-030` preflight, read-only: the development `SCHOOL_ADMINISTRATOR` role (account `qa.principal`, QA School) holds none of `committee.*`, `branding.*` or `document.*`, so the Principal sees neither *Committees*, *School Branding* nor *Compliance Documents*. The Trust Super Administrator role holds them.
- **Also found:** the development accounts `dev.legal.editor` and `dev.legal.publisher` are `INACTIVE`; `dev.platform.owner`, `qa.trustee` and `qa.principal` are active and verified.
- **Handling:** recorded only. No role bundle, default permission or hard-coded access rule was changed. The screens follow the server's permissions. For the dedicated RBAC initiative.
- **Development-account decision (`DEV-RBAC-001`, 20 December 2026, Product Owner):** `qa.principal` was given the 88 School-applicable Tier A permissions for functional acceptance. Seven permissions are **explicitly deferred** and remain absent from that account: `academic_capacity.approve`, `approval_policy.manage`, `role.manage`, `membership.manage`, `school.administer`, `student_government_id.reveal`, `student_privacy.approve`. This is a temporary development-account decision, **not a permanent product-wide role definition**; the default School Administrator bundle is unchanged and this risk stays OPEN. All seven must be reconsidered by the comprehensive RBAC initiative.
- **Verified (`FE-ACCESS-001-R1`, 20 December 2026):** applied through the role API (9 to 97 permissions, audited); both accounts signed in by the Product Owner; screens and refusals recorded in [the access record §7](DEV-ACCOUNT-ACCESS-PROPOSAL-2026-12-20.md).
- **Update (`RBAC-IMPL-001-R2` & `MIG-RBAC-001`, 20 December 2026):** **RESOLVED in Database & Backend; persistently activated on `school_erp_dev` at revision `0044`.** Product-provided `SCHOOL_PRINCIPAL` template (`97` permissions, retaining `student_sensitive.view` and excluding `student_sensitive.manage`, `student_consent.configure`, `student_retention.approve`, `student_exchange.use`, `approval_policy.manage`, `membership.manage`, `school_lifecycle.manage`, `student_government_id.reveal`, `student_privacy.approve`) is seeded read-only alongside 7 other templates (`214` total mappings). `update_role_bundle` optimistic concurrency defect fixed (`row_version` advances on permission-only edits; no-ops preserved; stale updates rejected `409`). Historical QA Role ID `2` (`97` permissions) preserved untouched. *Residual:* Frontend template/RBAC administration UI (`RBAC-027`–`029`) remains `Pending`. `SCH-014` / `RISK-SF-010` remains **OPEN**.

### `RISK-SF-012` — Capacity plan approval could bypass a mandatory Trust rule and was not traceable (`BG-1`, 20 December 2026, RESOLVED pending acceptance)

- **Found (SCH-FE-BASELINE-002; reproduced 20 December 2026 on a disposable stack):** `submit_capacity_plan` chose its rule with a private query that ranked a School rule above a Trust rule and ignored `is_mandatory`; the create-time guard compared `rule_code` only. With a mandatory Trust rule (24 h) active, a School manager's differently coded School rule (720 h) governed the next submission. Every capacity request recorded `policy_rule_id = NULL`, no `approval_request.created` event was written, and the payload held only year, scope level, seats and revision.
- **Correction (Product Owner authorized, 20 December 2026; no schema change):** `resolve_governing_rule` now accepts `rule_code=None` to resolve by workflow, and capacity submit/approve use it (mandatory Trust, then School, then ordinary Trust; two rules at the strongest tier are refused with `409` rather than ranked). The create/activate guard now also refuses a School rule over a mandatory Trust rule for the same pinned workflow (`CAPACITY_PLAN` / `APPROVE`) whatever its code; other request types still resolve per `rule_code`. A submission now checks the rule's `create_permission`, records `policy_rule_id`, writes `approval_request.created` (tier, displaced rules, plan and revision) in the same transaction, and carries School, year, configuration, class/stream/section, Campus, period, proposed and previously approved seats. Historical requests are unchanged. Frontend: approval detail shows the capacity summary; capacity submit, approve and reject are enabled.
- **Evidence:** `backend/tests/test_sch026_capacity_approval_bg1.py` (`7` tests: mandatory precedence despite a different code, School refusal, School-only and ordinary-Trust override still work, ambiguity refused, enriched payload, separation of duties, stale version, isolation, revision keeps approved capacity, rejection keeps history, concurrent approve and reject); `test_sch014_approval_precedence`, `test_school_foundation_009/_009_r1/_010`, `test_consolidated_remediation_001` and `test_sch015_authorization_boundaries` re-run; browser `planning`.
- **Update (20 December 2026, `SCH-FE-014-020` follow-up):** Root cause confirmed and fixed in `backend/tests/test_sch026_capacity_approval_bg1.py:217`: after `assert codes == [200, 409]` passed, the list query omitted `include_history="true"`, so a winning `REJECTED` plan was excluded by `list_capacity_plans` (`planning_service.py:1138-1139`). Re-run on disposable MariaDB (`school-erp-verify-477d82fe`, removed): **`7/7` passed** (`47.43s`, exit `0`).
- **Remaining:** audit events are platform-only and were verified by test, not the browser. Acceptance by the Technical Architect and Product Owner is pending.

### `RISK-SF-013` — Run status showed a terminated process as `RUNNING` (20 December 2026, corrected)

- **Found (`FE-ACCESS-001-R1`):** `infrastructure/bounded-run.ps1 -Status` reported the recorded state, so a run whose supervisor was killed stayed `RUNNING`, and a reused process id could be mistaken for the run.
- **Correction (SCH-027 assignment):** status is resolved from the recorded process id and its start time; `ORPHANED` (supervisor gone, child alive) and `UNKNOWN` (both gone, no exit code, never reported as success) are reported; no waiting is involved.
- **Evidence:** 14 checks with harmless disposable commands (normal completion, failure, timeout, live, orphaned, terminated, reused id); 5 failed before the correction and all pass after it. Script and pre-correction copy: `D:\School-ERP\Verification-Evidence\SCH-027\`.

### `RISK-SF-014` — Working pattern and shift boundaries (20 December 2026, decided; L-6 corrected and verified for patterns and shifts)

Observed while completing the `SCH-027` screens; decided by the Product Owner in `DEC-SCH-027` ([ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md)).

- **L-6, working patterns: corrected and verified (`SCH-FE-027-R1`).** An open-ended Campus pattern applied again when the same Campus was reassigned.
- **L-6, Campus shifts: corrected (`SCH-FE-027-R2`).** Reproduced on a disposable database (13 of 14 new tests failed), then resolved by the same assignment rule; readiness and year rollover follow it. Verification is recorded in [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md).
- **Fallback, shift overlap, overnight shifts, historical permissions:** accepted as they behave.
- **For later consideration (found during verification, not corrected).** When `bounded-run.ps1` stops a run at its deadline, the script's own cleanup does not run and the disposable container, volume and network remain. *(Corrected 22 December 2026, `AGENT-GOVERNANCE-REMEDIATION-001`: the scripts register what they own and the runner removes it after a timeout; verified with synthetic resources only, not with a real environment script.)* Test suites outside `SCH-027` were not audited for reliance on the host clock.
- **Limitation.** The warning shown before ending or cancelling an assignment counts records only for a caller who can read the School's academic setup; others see the same warning in general terms (RBAC backlog).

### `RISK-AUTH-003` — Codes and links lost or retained by email delivery (24 December 2026, OPEN)

A process stop between the response and the send loses a one-time code or link; the user requests another. Sent MIME messages stay in the sending mailbox's Sent Items with an unexpired code or link until removed. The first is accepted (`AUTH-BATCH-003-R1`). Before live email: mailbox access restriction and short retention for the second.

### Unexplained test failure to investigate (24 December 2026, OPEN)

`test_mobile_otp_login_session_csrf_fixation_privacy_and_isolation` failed once in an interrupted `AUTH-BATCH-003-R1` run and passed in later runs. The error was not captured. Assigned to independent assessment; not explained.

### `RISK-AUTH-001` — Reassigned or shared mobile numbers (24 December 2026, OPEN: mitigated, policy approved)

SMS proves possession of a number only. Mitigation (`AUTH-BATCH-001-R1`): SMS off in `production` and `staging`; not step-up or recovery proof over a stronger credential. Still possession alone where SMS is enabled: SMS sign-in, and accounts with only a number. Outstanding under `AUTH-033`, `AUTH-034` and `AUTH-036`. `AUTH-BATCH-003`: a number alone no longer recovers an account holding a membership or platform role; SMS switched off now also refuses redemption of codes and links already issued. No reassignment signal from a provider exists yet. `AUTH-BATCH-003-R1`: no SMS password recovery is sent to any account; SMS sign-in and mobile-only accounts still rest on possession. **Do not enable SMS** until the restrictions in [AUTHENTICATION-API-SECURITY.md](AUTHENTICATION-API-SECURITY.md) are closed.

### `RISK-AUTH-002` — No recovery for an account without a verified contact (24 December 2026, OPEN)

No safe delivery channel exists for such accounts, so no assisted recovery was built and no administrative bypass added. **`AUTH-022` AC-07 is outstanding and depends on `AUTH-034`**, which implements the approved design (`DEC-AUTH-034-ASSISTED-RECOVERY`).

### `RISK-UAT-001` — Platform sign-in sends nothing when a Turnstile site key is built in without `-Turnstile` (25 December 2026, OPEN: investigate before UAT)

With a local Turnstile site key in the web build and the E2E stack started without `-Turnstile` (bot check not enforced by the server), `dashboard-workspaces.spec.ts` fails at Platform Owner sign-in: "Sign in" becomes enabled and is clicked, and no sign-in request is sent. Reproduced on `310c4c0` without `PERF-FIX-001`, so it is not caused by that change. The spec passes without the key, and passes with `-Turnstile` (Cloudflare test keys). **Not established:** the cause, whether a person can hit it, and whether a UAT configuration with a real site key is affected. The key in the developer's local `.env.local` is itself a Cloudflare test key, the same one the harness uses with `-Turnstile`, so no real site key has been exercised. **Before UAT:** find the cause and verify Platform and institutional sign-in with the UAT key configuration.

### `RISK-PERF-001` — Deferred performance findings (25 December 2026, OPEN: accepted with deferral by the Product Owner)

`PERF-FIX-001` was accepted with these items deferred. Finding numbers are from `PERF-ASSESSMENT-001`.

| Item | What remains |
|---|---|
| `P1-01` | Request waterfall on cold entry to Trust and School screens |
| `P1-03` | Loading state flashes on every revisit; `useResource` discards data |
| `P1-04` | `/auth/me` and `/auth/workspaces` grow per membership (11/16/21 and 16/27/38 SQL statements for one, two and three organizations). Measured and held by a query-budget test; not batched |
| `P2-03` | Two sequential calls to obtain the CSRF token before a session's first change |
| `P2-04` | No per-request memoization of `resolve()` |
| `P3-01` to `P3-04` | Inactive `useResource` objects, connection pool size for the pilot, duplicate sidebar code, unused `web/public/` files |
| Found during the work | A campus save re-reads campuses twice and assignments four times |
| Found during the work | `/dashboard` appears to mount two legal banners (read in code, not observed) |
| Found during the work | A workspace refresh requested while one is in flight is dropped |

No improvement in elapsed time was demonstrated on localhost; the measured gain is fewer requests. Local timings are not production measurements.

## Part II — Incident register (preserved source)

## Incident register

**Status:** historical record. Entries are facts and evidence only; they are not product decisions
and are **never rewritten** — corrections are added as dated notes. Separate from
Part I of this document (open technical risks; formerly `FOUNDATION-TECHNICAL-RISKS.md`,
now consolidated here).

### INC-001 — Persistent `school_erp_test` migrated from `0005` to `0019` without authorization

- **Raised:** FOUNDATION-FIX-001 (reported by the agent that did it); investigated in FOUNDATION-CLOSURE-001, 9 December 2026.
- **What happened:** the persistent `school_erp_test` database (container `school-erp-mariadb`) was upgraded by Alembic from revision `0005` to `0019` as a side effect of backend verification work, without Product Owner authorization. `school_erp_dev` was **not** touched and remains at `0005`.
- **Investigation (read-only; nothing was changed, restored or downgraded):**
  1. Current revision: `school_erp_test` = `0019`; `school_erp_dev` = `0005`.
  2. Tables: 38 in `school_erp_test` (25 in `school_erp_dev`). The 13 extra tables — and all `0006+` columns — carry creation times of 2026-12-09 13:36:18–19, a single burst, consistent with one `0005 -> 0019` run. The tables from `0001–0005` date from 2026-12-08 02:30–02:33; `_t_scratch` from 2026-12-07.
  3. Pre-migration state: **cannot be established from the database or history.** No binary log (`log_bin=OFF`), no general log, no backup of `school_erp_test` (the dumps under `%LOCALAPPDATA%\SchoolERP\backups` are of `school_erp_dev` and the whole instance on 2026-12-07; none contain `school_erp_test` data). The `0005` starting revision rests on the agent's own report, not on independent evidence.
  4. Additive or destructive: by reading the `0006–0019` migration code, the upgrade path is additive (new tables, columns, constraints). The only drop statements in upgrade code are in `0017` (drops `mfa_factor` and two `auth_session` columns; `mfa_factor` was created by `0015` in the same run and `0017` refuses to run if it holds rows without an explicit approval variable) and none rewrite existing data. `0019` runs one backfill `UPDATE school ...` and refuses if a standalone organization has several schools; `school` is empty. No `DELETE` or `TRUNCATE` is present.
  5. Data effects: all application tables in `school_erp_test` are empty except `permission` (17 permission-catalogue rows, not application data) and `user_account` (1 row, id 816, `platform.example.com`, created 13:37:28, **after** the migration finished, i.e. a test-run artifact, not pre-migration data). The backend test suite is documented to share and empty this database's tables on every run, so it holds no durable data by design. No evidence of lost application or test data was found; the absence of any before-image means this is an absence of evidence, not proof.
  6. Backup/recovery evidence: none for this database. A pre-migration dump was not taken.
  7. Corrective action: **none is necessary on the evidence.** The state is a correctly migrated test schema. Recovery/downgrade was deliberately **not** performed (it would itself be an unauthorised write and the migrations' downgrades refuse in several cases). Residual action for the Product Owner: acknowledge the incident; decide whether the test database is formally disposable. The divergence between `school_erp_dev` (`0005`) and `school_erp_test` (`0019`) remains and `school_erp_dev` should be migrated only on the Product Owner's authorization after a dump (the README procedure).
- **Process lesson:** take and verify a dump of any persistent database before running a migration against it, and run verification against a disposable instance (`infrastructure/verify-environment.ps1`).
- **Status:** CLOSED as to damage assessment on the evidence above; authorization breach remains on record. Do not edit this entry; add dated notes below.

#### Dated Note — 2026-12-10 (FOUNDATION-RCA-001 / FOUNDATION-RCA-002)

- **Root cause confirmed:** `backend/tests/conftest.py` checked only `host in LOOPBACK_HOSTS` and forced `database="school_erp_test"`, while `backend/migrations/env.py` allowed `school_erp_test` on any host/port. Running `pytest` with default `%LOCALAPPDATA%\SchoolERP\*.env` (`127.0.0.1:3306`) connected to persistent `school-erp-mariadb` and executed `alembic upgrade head` (`0005` → `0019`) at `2026-12-09 13:36:18–19` UTC (corroborated by `school-erp-mariadb` warning at `13:38:37` UTC).
- **Safeguards implemented:** Added `EnvironmentClass` (`backend/app/db/config.py`), shared fail-closed target validation (`backend/app/db/safety.py`), provisioned `disposable-env.json` run identity verification, unique disposable database names (`school_erp_v_<runid>_dev` / `_test`) in `infrastructure/verify-environment.ps1` and `infrastructure/provision-database.ps1`, and explicit persistent-migration approval/target/backup gates in `backend/migrations/env.py`.
- **Verification:** Negative safety tests in `backend/tests/test_db_safety.py` and full disposable verification via `infrastructure/verify-environment.ps1`.
- **Historical status:** Pre-migration state of `school_erp_test` remains unprovable (no binlog, general log, or backup of `school_erp_test`). No downgrade or restoration was performed.

---

### `RISK-RBAC-001` — Activated migration `0044` downgrade foreign-key ordering defect (21 December 2026, OPEN — HISTORICAL LIMITATION)

- **Affected migration:** `backend/migrations/versions/0044_rbac_role_templates_and_scope_split.py` (activated on `school_erp_dev` under `MIG-RBAC-001`, 20 December 2026; immutable, SHA-256 `00AE669ADB1CDA5C25A34FA6063587E73F64B95971843D6E1B5DDBD9536C721A`).
- **Root cause:** `downgrade()` executes `DELETE FROM permission WHERE code = :code` for `membership.remove_school` and `school_lifecycle.manage` *before* calling `op.drop_table("role_template_permission")`. Because `role_template_permission.permission_id` references `permission.id` through foreign-key constraint `fk_role_template_perm_permission`, MariaDB deterministically refuses the downgrade with error `1451` (`Cannot delete or update a parent row: a foreign key constraint fails`).
- **Implications for downgrade-based recovery:** Automated Alembic downgrades crossing `0044` (for example `0045 -> 0034`) fail deterministically and cannot be used to roll back past `0044`. `test_db_migrations.py` does not encounter this defect because all of its downgrade tests target individual pre-`0029` revisions.
- **Approved recovery mechanism:** Activated migration `0044` must **not** be modified. **Verified backup restoration** (with schema-less dump, checksum verification, and disposable restore rehearsal per `MIG-01`–`MIG-05`) remains the approved recovery mechanism for `0044` and later revisions.
- **Preservation of historical migration preflight coverage:** `backend/tests/test_migration_graph.py::test_preflight_reads_a_disposable_database_without_changing_it` preserves its original `0034` historical behind-state assertions by upgrading an empty disposable schema directly to `0034`, asserting `read_database_revisions() == ["0034"]`, exit code `2`, `--allow-behind` exit code `0`, and then upgrading to `head` — without downgrading across `0044`.
- **Status:** OPEN — HISTORICAL LIMITATION (immutable activated migration; mitigated by backup-based recovery).

**RBAC-DB-BE-REMEDIATION-001-R1 observations (22 December 2026, Claude Code):**
- `RISK-002-B`: one run failed `test_a_school_grant_stays_in_that_school` (`AccessDenied school.view`) and `test_1_to_3_active_then_paused_then_resumed` (new authority not in force). Both passed in later runs, including a 5-pass repeat (280 of 280). Cause unconfirmed; **stays OPEN — MONITORING**.
- The `0044` downgrade limitation below also fails `test_residual_003_migrations.py::test_representative_0028_records_survive_the_candidate_upgrade_and_a_partial_failure`, on committed `f4f3ab3` as on the working tree. The test is unchanged and still needs a decision.
- `PO-20` implemented under `RBAC-PO20-IMPLEMENTATION-001` (22 December 2026), developer-verified; **independent acceptance pending**. Residual: account deactivation by tooling is enforced from the platform audit record, which a future retention process must keep; system-attributed lapse records would need a schema change. Evidence: `Reports\RBAC\RBAC-PO20-IMPLEMENTATION-001-*`.

**`AUTH-PASS-003` note (24 December 2026):** no risk status changes. `RISK-AUTH-001` (reassigned numbers), `RISK-AUTH-002` (no live recovery for accounts without a verified contact while assisted recovery is off), `RISK-002` and `RISK-002-B` stay open. The assisted-recovery device credential is no longer readable by script; injected script on this origin could still use it. The mobile OTP sign-in test that failed once in an interrupted run (`210512-fccbb3`) stays listed for independent investigation.

**`AUTH-INDEPENDENT-001` / `AUTH-FINAL-R1` note (24 December 2026):** no risk status changes. The assessment recommends keeping `RISK-002`, `RISK-002-B` and `RISK-AUTH-001` to `003` open (it logged one `RISK-002-A` error 123 on `user_invitation` with no resulting failure; the intermittent mobile OTP sign-in test passed twice). Live email qualification, legal review, UAT configuration and recovery-policy decisions stay open.
