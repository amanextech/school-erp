# VEENAKSHARA — Engineering Standards

> **Status: APPROVED.** Adopted by the Product Owner in `EOD-CHECKPOINT-004` (11 December 2026), from the `PRE-COMMIT-HEALTH-001` proposal.
> **Applies to:** every implementation agent (primary development agent: Claude Code, since 22 December 2026) and every human contributor. It covers the frontend (`web/`), the backend (`backend/`) and the database.
> **Precedence:** root [`AGENTS.md`](../AGENTS.md) governs agents, Git and testing. [`ARCHITECTURE-DECISIONS.md`](ARCHITECTURE-DECISIONS.md) and [`PRODUCT-SCOPE.md`](PRODUCT-SCOPE.md) govern architecture and scope. This document governs *how* code is written inside those decisions. It adds no new architectural layer, role or product feature.
> **Changes:** any change to this document needs Product Owner approval.

The rule behind every section: **reuse what exists before creating something new.** If a shared component, token, helper or API already does the job, use it. Write a second implementation only when there is a recorded reason, and add that reason to the module record in `docs/completed-work/`.

---

## 1. Frontend design system (mandatory)

### 1.1 Two approved design foundations

| Area | Authoritative files | Used by |
|---|---|---|
| Institutional and public | `web/src/design-system/` (`index.ts` exports `brand`, `button`, `data-table`, `dialog`, `feedback`, `forms`, `password-field`, `layout`); tokens and themes in `themes.css`; brand tokens `--color-brand-navy` / `-purple` / `-gold` | `/`, `/dashboard`, `/account/*`, `/trusts/*`, `/register`, `/forgot-password`, `/reset-password`, `/invitations/*` |
| Platform Administration | `web/src/components/platform/ui.tsx` (primitives); `platform.css` (`pa-` classes, `--pa-*` colour tokens, `--pa-fs-*` type tokens); `shell.tsx` (header, sidebar, footer); `icons.tsx`; `gate.tsx` | `/platform/*` |
| Legal pages | `web/src/components/legal/` (`legal-catalog.ts`, `legal-footer.tsx`, `legal-shell.tsx`, `legal-page-layout.tsx`, `safe-markdown.tsx`) | `/legal/[slug]` and every footer |

Keeping the two foundations separate is **intentional**, because each workspace has its own approved design. Do not merge them. Do not create a third foundation for a new module.

### 1.2 Rules

1. **Reuse the shared components.**
   - Institutional and public pages: `Button` / `buttonClass`, `DataTable`, `ConfirmationDialog`, `Badge` / `StatusBadge`, `Notice`, `LoadingState` / `EmptyState` / `ErrorState`, form fields and `PasswordField` from `@/design-system`. Loading and error states use `ResourceView` from `@/components/api-states`.
   - Platform pages: `PageHeading`, `Panel`, `Metrics`, `Badge`, `Callout`, `NotAvailable`, `FailureCallout`, `Loading`, `DataTable`, `Pager`, `Field`, `Tabs`, `Stepper`, `buttonProps`, `notPermitted` and `useLeaveGuard` from `components/platform/ui.tsx`.
2. **Never recreate these locally:** buttons, tables, cards or panels, headings, status badges, form fields, pagers, loading states or error states. The exception is a documented reason.
3. **Never copy CSS between page components.** Add a shared class to the owning stylesheet instead.
4. **New CSS uses tokens, not literals.**
   - Platform: `--pa-*` colours and `--pa-fs-*` font sizes.
   - Institutional: Tailwind theme tokens from `themes.css`.
5. **Branding.**
   - Use `BrandLogo`, `BrandEmblem` and `BrandIdentity` from `@/design-system`, and the files in `public/brand/`.
   - Never copy logo markup, redraw the artwork or hardcode brand colours in a page.
   - Follow [`BRAND-GUIDELINES.md`](BRAND-GUIDELINES.md).
6. **Keep the shells separate.** Never copy the Platform header or sidebar into institutional pages, and never copy the institutional `AppShell` / `layout.tsx` into Platform pages.
7. **Legal links come only from `legal-catalog.ts`.**
8. **Preserve responsive and accessible behaviour.**
   - Labelled fields go through `Field` or the design-system form components.
   - Actions are real `<button>` and `<Link>` elements.
   - Messages use `role="alert"` or `role="status"`.
   - Tables use `th scope="col"`.
   - No horizontal overflow at 375 px.

### 1.3 Approved Platform Administration design (do not change without Product Owner approval)

- **Colours:** navy `#102C59` (`--pa-navy`); saffron-orange accent `#E87924`; white cards; colourful outline icons (`icons.tsx`).
- **Branding:** English **VEENAKSHARA** with Hindi **वीणाक्षर**, and the enlarged square logo (a 68 px white tile with `object-fit: contain`).
- **Header and navigation:** a single-row desktop header (92 px) and a collapsible sidebar (a 72 px rail; a drawer on mobile).
- **Footer:** a compact navy footer carrying all **seven** legal links.
- **Platform navy versus brand navy:** Platform navy `#102C59` intentionally differs from the general brand navy token `--color-brand-navy` `#082A59`. Keep both. Do not change approved colours just to make token values identical.

### 1.4 Existing CSS literals

`platform.css` still carries literals ported from the approved mockups:
- near-identical light background tints;
- literal font sizes alongside the `--pa-fs-*` tokens;
- several different border-radius values.

These are **P3** cleanup items (backlog H-04 and H-05). Do not mass-replace them. Consolidate an existing style only when a visual comparison shows no regression. New code uses tokens.

### 1.5 Component reuse and visual preservation

Do not interpret shared component reuse as authorization to change an approved design. When replacing or refactoring an existing component:
- preserve its approved visual appearance;
- preserve all existing functionality and accessibility;
- verify browser rendering (not only unit tests);
- identify and fix visual regressions before reporting completion.

---

## 2. Frontend data and state

| Rule | Where |
|---|---|
| All API calls go through `request()` and one client module per backend area. No ad-hoc `fetch`. | `web/src/lib/api/client.ts`, `web/src/lib/api/*.ts` (`auth`, `organizations`, `legal`, `platform`, `platform-legal`, …) |
| Current-user data comes only from `useSession()`. Pages never call `getMe()` and never fetch the session on their own. | `web/src/lib/session.tsx` |
| Screen data loads through `useResource`: one request per mount (a remount reuses the identical in-flight request), an explicit `reload()` after a change, and stale data dropped when the key changes. | `web/src/lib/use-resource.ts` |
| `request()` signals that access may have changed after a `403`, and after every successful non-GET request except those marked `readOnly` or matching the routine allow-list. The session then reloads and the active workspace is reselected. A path is added to the allow-list only when the server operation cannot change any role, grant, delegation, membership, session or other access right; an unlisted or new path refreshes. | `client.ts` `accessMayHaveChanged`, `isRoutineMutation` |
| The active workspace is also reselected when `/auth/me` reports different memberships or permissions. | `web/src/lib/workspace.tsx` |
| Returning to the window re-reads the session: simultaneous focus events share one request; after an answered refresh, further focus events within 10 seconds ask nothing; a failed refresh starts no cooldown. | `web/src/lib/session.tsx` `FOCUS_REFRESH_COOLDOWN_MS` |
| Do not cache roles, permissions or tenant data anywhere else. The only shared client data is deployment capabilities and legal status: memory only, at most 5 minutes, failures never kept, legal status tied to the user and session and cleared when the session ends. | `web/src/lib/shared-data.tsx` |
| A change made by someone else reaches an open screen on a refusal, a workspace switch, a reload or a return to the window, not on the next routine save. The server authorizes every request; the client state only shapes what is shown. | |
| API timestamps are UTC. Format them only with `formatDate` / `formatDateTime`, never with `toLocale*` in a page. | `web/src/lib/format.ts` |
| Pages gate themselves. Layouts always render `{children}`. | `components/platform/gate.tsx` (`PlatformArea`), `components/auth/entry.tsx` (`PlatformEntry`), `components/trusts/require.tsx` |
| Return navigation from legal pages uses the safe `from` helper. | `web/src/lib/legal-return.ts` |
| Bot checks use the existing Turnstile integration. Never disable it. | `components/auth/bot-check.tsx`, `lib/turnstile.ts` |
| Security headers and the CSP live in `security-headers.mjs`. Every relaxation needs a recorded reason in `APPLICATION-SECURITY.md`. | `web/security-headers.mjs`, `next.config.ts` |

---

## 3. Backend

| Rule | Where |
|---|---|
| **Boundaries:** routers in `app/api/*` stay thin; business rules live in service modules (`app/<area>/service.py`, `admin.py`, `registry.py`, …); persistence uses SQLAlchemy models (`app/<area>/models.py`). | `backend/app/` |
| **Transactions:** service writes run inside `service_transaction`, and authority writes use `@authority_operation`. MariaDB 1020 / 1205 / 1213 map to `ConcurrentUpdate` (409). A business transaction is **never retried automatically**. | `app/db/transaction.py` |
| **Reads stay reads:** a mandatory read must not fail because of a best-effort write. Run that write in its own short transaction and let it be skipped safely (REL-001 pattern). | `app/authn/service.py` `lookup_valid_session` / `_touch_session` |
| **Authorization** uses the existing checks: `require_platform_role` / `require_platform_owner`, `resolve` (tenant and school permissions) and `guarded` (audited denials). Authority is never inferred from a route, username, email or email domain. | `app/platform/service.py`, `app/authz/access.py`, `app/audit/denials.py` |
| **Tenant and school isolation** is enforced in services. Platform reads expose registry metadata only, never student, guardian or fee records. Support access needs an active, scoped, expiring grant. | `app/platform/registry.py`, `app/authz/access.py` |
| **Validation:** use the shared helpers, never copies. | `app/validation.py`, `app/authn/profile.py` (person names) |
| **Search:** user text in `LIKE` goes only through `contains_pattern` / `prefix_pattern`. | `app/db/patterns.py` |
| **Bounded reads:** every list has a maximum `limit` and an `offset`. Counts use aggregates. Related data is fetched in a batch, never one query per row. | `registry.py`, `audit/repository.py`; budgets in `tests/test_query_budget_health001.py` |
| **Errors:** use the standard mapping (`InvalidInput` → 422, `AccessDenied` → 403, `NotFound` → 404, `Conflict` / `ConcurrentUpdate` → 409, unauthenticated → 401). An unexpected error is logged with its correlation id and returns a generic 500. Response bodies never carry internals. | `app/errors.py`, `app/main.py` |
| **Audit:** sensitive actions are audited. No secret, password, token, cookie or OTP ever appears in an audit row or a log. | `app/audit/events.py`, `app/audit/repository.py` |
| **No bypass:** no direct SQL or database edits to get around business rules. Persistent data changes go only through an authorized, audited path (CLI or API) after a verified backup. | `app/platform/cli.py` |
| **API conventions:** versioned under `/api/v1`. Writes need a CSRF header on cookie sessions. Create calls are idempotent where `Idempotency-Key` is supported. Optimistic concurrency uses `expected_row_version`. Contracts are recorded in `FOUNDATION-API-REFERENCE.md` and `web/tests/contract/openapi.json`. | `app/api/*`, [`FOUNDATION-API-REFERENCE.md`](FOUNDATION-API-REFERENCE.md) |
| **Migrations:** Alembic only (`backend/migrations/versions/`). Applying a migration to a persistent database needs explicit Product Owner authorization. | `backend/migrations/` |
| **Assignment periods:** never compare `role_assignment.starts_at`/`ends_at` with a clock directly; use the conditions in `app/authz/clock.py` (a structural test enforces this). Platform support grants are not yet on this clock. | `app/authz/clock.py` |
| **Unknown is not "none":** a protective check that cannot judge authorization state must refuse, never count zero. | `app/authz/service.py` `keeping_an_administrator` |
| **Effective-dated history (implemented 16 December; Product Owner decision L-4 open):** new settings, policy activations, patterns and shifts may not start in the past. | service modules |
| **Lock order:** writes that must be ordered against revocation take the organization lock before reading. | service modules |

### 3.1 Authentication

- **Exactly two sign-in entry points:**
  - `/platform` for Platform Administration;
  - `/` for institutional sign-in.
  `/login` redirects to `/`.
- **One shared engine; authority comes from the backend.** The authentication engine is shared, but access always comes from verified backend records (platform operator and role assignments, organization memberships and role grants). After a sign-in at the wrong entry point, the account is signed out again.
- **Preserve:**
  - password sign-in;
  - sign-in with a verified email or mobile number;
  - the approved OTP alternatives;
  - Cloudflare Turnstile;
  - server-side sessions (absolute and idle timeouts, revocation);
  - recovery;
  - the platform/institutional authorization boundary.
- **Do not introduce** authenticator-app TOTP or MFA.

---

## 4. Session reliability (REL-001, must remain intact)

- **Backend:** session validation is a read-only transaction. The activity update is a separate best-effort transaction, at most once per `touch_interval`, guarded by `status = ACTIVE`, and skipped on conflict.
- **Frontend:** `useResource` never sends two identical in-flight mount requests. The session is fetched only by `SessionProvider`, which follows the refresh rules in section 2.
- **Never:**
  - put a database write back into a mandatory session-read transaction;
  - add page-level session fetching or duplicate `/auth/me` calls;
  - cache authentication data across users or tenants;
  - turn an authentication failure into a silent success;
  - hide or swallow an unexpected server exception.
- **RISK-002 stays OPEN.** The intermittent `500` once seen on `/auth/me` is unexplained because its traceback was not captured. Fixing the confirmed `409` does not fix the `500`.

---

## 5. Performance

1. **Measure first.** Identify the slow request, query or component; record a comparable baseline (request count, SQL statement count, timing); find the actual cause.
2. **Measure again after the fix,** and confirm that correctness and authorization are unchanged.
3. **Frontend:**
   - use the shared session state, the shared API clients and `useResource`;
   - use the shared formatters;
   - paginate lists;
   - avoid duplicate requests;
   - keep component boundaries sensible and avoid unnecessary re-rendering.
4. **Backend:**
   - keep reads bounded and fetch related data in batches (no N+1);
   - use aggregate counts and the existing indexes;
   - keep transactions short;
   - apply authorization consistently.
5. **No speculative caches or indexes without evidence.** A new index is a migration and needs approval.
6. **Local development timings are not production scalability measurements,** and must never be reported as such.

---

## 6. Mandatory development workflow

The same workflow appears in root [`AGENTS.md`](../AGENTS.md):

1. **Read before coding:**
   - the root and subdirectory `AGENTS.md`;
   - `docs/completed-work/PROJECT-STATUS.md` and the module record;
   - this document;
   - the API contracts;
   - the related implementation;
   - the open risks.
2. **Reuse before creating:** search for:
   - shared UI components and tokens;
   - existing APIs, services and repositories;
   - validation, authentication and authorization helpers;
   - date formatters;
   - test helpers.
3. **Work within the approved scope.** Routine engineering decisions need no repeated approval. For a consequential decision, document the options and stop that part.
4. **Verify proportionately.**
   - UI: TypeScript, ESLint on the affected files, focused Vitest, and a browser check.
   - Backend: focused API, authorization and database tests in the disposable environment.
   - Shared code: also test the affected consumers.
   - No full historical regression without Product Owner authorization.
5. **Pre-commit health review before every major Git checkpoint,** proportionate to the change. Check:
   - reliability;
   - security boundaries;
   - duplicate or stale code;
   - design-system reuse;
   - performance clues;
   - focused test results;
   - documentation consistency;
   - unintended files and secrets.
6. **Stop at the Git boundary.** No staging, committing, pushing, rebasing, resetting, cleaning or force-pushing without explicit Product Owner authorization. Read-only Git inspection is allowed.
7. **Zero-known-defect closure policy (`INDEPENDENT-AUTHORITY-REMEDIATION-001`):** Every actionable finding (Medium, Low, or actionable Informational) identified in an accepted technical assessment must be resolved in its assigned pass rather than deferred by severity; only explicitly deferred scope, pending Product Owner decisions, and separately scheduled cross-layer integration may remain open, with exact evidence recorded.
8. **Provider availability versus application failure (`PRODUCT-SCOPE-REVISION-001`, 15 December 2026).**
   - Repeated HTTP `503` responses from the AI model provider or agent tooling are an availability condition, not an application failure.
   - Record them separately. Never report them as product defects or as passing evidence.
   - Check whether a verification process is already running, or has already finished, before launching it again. Never blindly repeat a previously launched verification process.
   - An interrupted run never counts as verification.
9. **Shared services, separate acceptance (`PRODUCT-SCOPE-REVISION-001`).** Infrastructure shared by several activities (documents, branding, numbering, institutional appointments, import) is implemented once and reused. Shared infrastructure completion, module-specific adoption and module-specific business acceptance are reported separately. Completing one never marks another activity complete ([PRODUCT-SCOPE.md](PRODUCT-SCOPE.md#shared-services-versus-business-acceptance)).

---

## 6A. Database migration lifecycle — milestone-based persistent activation (`PRODUCT-SCOPE-REVISION-001`, approved 15 December 2026)

**Status: APPROVED by the Product Owner** (decision `MIG-01`, [ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md#product-scope-revision-001-supplement--milestone-based-persistent-migration-activation-15-december-2026)). It supersedes the earlier practice of activating each assignment's migration on `school_erp_dev` once that assignment was complete (for example `SCHOOL-FOUNDATION-004-R2`). Activations performed under the earlier practice stay valid.

**Numbering (`LAPTOP-SWITCH-001`, 20 December 2026):** new revisions take the next sequential identifier from `0044`, each following the previous number alone ([PARALLEL-WORKSTREAMS.md §3](PARALLEL-WORKSTREAMS.md#3-migration-numbering-and-graph-rules)). Historical revisions are not renumbered or edited.

### 6A.1 Four separate stages

| Stage | Meaning | Who and when |
|---|---|---|
| 1. Migration creation | An individual Alembic revision is written whenever an actual schema change requires it | The implementing agent, within the assignment |
| 2. Disposable verification | The **complete applicable chain** is applied to fresh disposable databases, with focused Backend tests, `alembic check`, grants, populated upgrade rehearsal where appropriate, and backup, restore, restart and damaged-backup drills | The implementing agent, every assignment; independent verification when assigned |
| 3. Technical acceptance | The Technical Architect accepts the assignment's scope; for milestones, an independent assessment comes first | Technical Architect, then Product Owner |
| 4. Persistent activation | Accumulated, accepted candidate migrations are applied **together, in sequence**, to `school_erp_dev` after a major accepted milestone | Only with explicit Product Owner approval |

### 6A.2 Rules for candidate migrations

- **One revision per assignment.** Keep candidate migrations individual and traceable. Do not merge several development assignments into one large migration file. Consolidated activation applies to the **chain**, not to how migration files are created.
- **Stable dependencies.** Once a candidate migration is the parent of later candidate migrations, treat it as a stable dependency. Any correction must consider compatibility with the downstream migrations and be followed by verification of the complete chain.
- **Immutability.** A migration that has been activated on any persistent database is never rewritten. Corrections go into a new revision.
- **No incompatible operation.** The application must not run against a persistent database at an incompatible revision. A working tree whose code needs unactivated candidate migrations is exercised only against disposable databases at the matching head, never against persistent `school_erp_dev`.
- **Earlier activation by exception.** Activating before the milestone is possible only for a genuine integration requirement and with explicit Product Owner authorization.

### 6A.3 Five revision and scope states (report each separately)

| State | Definition |
|---|---|
| Repository migration head | The newest revision file in `backend/migrations/versions/`, whether verified or not |
| Latest verified candidate revision | The newest revision whose complete chain passed disposable verification on the current source |
| Persistent database revision | `alembic_version` on `school_erp_dev` (and separately on legacy `school_erp_test`) |
| Accepted implementation scope | Activities whose implementation the Technical Architect or Product Owner has accepted |
| Persistently activated implementation scope | Accepted scope whose migrations are applied on `school_erp_dev` |

None of these implies another. For example, accepted scope may remain unactivated.

### 6A.4 Preconditions for consolidated persistent activation

1. An independent technical assessment of the milestone has been completed.
2. Every confirmed actionable defect is closed (zero-known-defect closure, §6 item 7).
3. The complete accumulated chain has been rehearsed from the current persistent revision to the target head, against representative populated data, on disposable infrastructure, including `alembic check`, grant reconciliation and downgrade-refusal checks.
4. A verified persistent **pre-migration backup** exists, and that backup has been **restored on disposable infrastructure** and checked.
5. The Product Owner has explicitly approved the activation.
6. Migrations are executed **sequentially and under control** (`school_erp_migrator`, one revision at a time or in a monitored chain), recording each revision reached.
7. Persistent database and authorization integrity are verified afterwards: revision, table, constraint and index counts, permission catalogue, `role_permission`, least-privilege grants, `alembic check`, and focused read checks.
8. A verified **post-migration backup** exists, and its restoration has been checked.

### 6A.5 Controlled recovery

MariaDB DDL is **not transactional**: each `CREATE`, `ALTER` and `DROP` commits implicitly. A failure partway through a chain can therefore leave the database at an intermediate revision, or with a partly applied revision. **Never assume the whole chain rolls back atomically.** Recovery procedure:
1. Stop and record the error, the last `alembic_version` reached, and the observed schema state. Do not retry blindly.
2. Keep the application stopped, or on the last compatible code, while the database is not at a known compatible revision.
3. Preferred recovery: **restore the verified pre-migration backup** to `school_erp_dev`, after a forensic copy of the failed state where practical. Then confirm the revision, counts and grants match the pre-activation record.
4. Do not hand-edit `alembic_version` or partially applied objects except as part of a recovery plan the Product Owner has approved.
5. Downgrades are used only where the revision supports them safely and no customer data would be lost. Downgrade-refusal safeguards stay in force.
6. Diagnose on disposable infrastructure, correct by **new** revisions (or, for never-activated candidates, a chain-verified correction), repeat the full-chain rehearsal, and request approval again.

### 6A.6 Safeguards that stay in force

Fresh disposable migration verification; focused Backend verification; appropriate populated upgrade rehearsals; least-privilege database grants; Alembic schema consistency checks; historical data preservation; downgrade refusal; immutability of activated migrations; zero-known-defect closure; cleanup of disposable resources.

### 6A.7 Future production baseline (approved evaluation only)

Before the first production release, evaluate whether a consolidated clean-installation database baseline is appropriate. This approves an **evaluation only**: no migration file may be consolidated or removed now. Any future baseline must preserve schema equivalence, constraints, indexes, seed data, the permission catalogue, least-privilege grants, historical migration traceability, applicable upgrade paths and recovery compatibility.

---

### 6A.8 Activation and recovery runbook for `0028` → `0035` (executed on `school_erp_dev` 16 December 2026 under `MIG-EXCEPTION-0035`)

The execution record is in [INFRASTRUCTURE-AND-DATABASE.md](completed-work/INFRASTRUCTURE-AND-DATABASE.md). Keep the steps for recovery and for any other environment; each new activation needs its own approval.

**Before**
1. All §6A.4 preconditions met and recorded.
2. Application stopped. Fresh verified backup if `school_erp_dev` changed since 16 December 19:26, restore-checked.
3. Record the live privileges and compare them with `DB-REHEARSAL-0035\grants\privileges-0-baseline.txt`; resolve differences first.
4. Set the witness path (`SCHOOL_ERP_AUTHZ_CLOCK_WITNESS`) to durable storage outside the database and its backups; its folder must be writable (a `.lock` file is kept beside it).

**Execute**
1. Grant step A (`activation-dev-only-grants.sql`).
2. Upgrade sequentially as `school_erp_migrator` through the persistent-migration guard, recording each revision.
3. Grant step B, only after `0035`. Do **not** run `provision-database.ps1` unmodified against the persistent server: it also re-grants legacy `school_erp_test`.

**Verify:** revision `0035`; `95` tables, `43` permissions, `95` `role_permission` rows (if data is unchanged); `alembic check`; one `authorization_clock` row and two triggers; administrator sign-in and permission checks; then a post-migration backup, restore-checked.

**Recover**
1. Stop. Record the error and `alembic_version`; keep a forensic copy where practical. Do not retry blindly, hand-edit `alembic_version` or downgrade.
2. **Drop and recreate** the database, then load the pre-migration backup (loading over it leaves the new tables).
3. Confirm revision, counts and grants. Run only code compatible with the restored revision.
4. After restoring a backup **taken at `0035`**, run `python -m app.authz.clock_admin recover` before serving; it records lapsed assignments as revoked. Not needed for a return to `0028`.
5. Marks pushed into the future by a faulty time source: `clock_admin reset --application-stopped`, and delete witness files on other hosts.

`backend/README.md` describes fix-forward for an ordinary failed migration; for milestone activation, §6A.5 and this runbook govern.

---

## 7. Backlog recorded at adoption (11 December 2026)

| Ref | Item | Priority | Direction |
|---|---|---|---|
| H-01 | The legacy Platform routes `/trusts/platform`, `/trusts/new` and `/trusts/onboard-school` duplicate `/platform/*` and are still linked for owners in `components/app-shell.tsx`. | P2 | Accepted direction: redirect to `/platform`, `/platform/organizations/new` and `/platform/schools/new` in a later focused cleanup. Keep `/trusts` and `/trusts/[trustId]`, which institutional users still use. Route mapping and affected tests are in the [handover](ANTIGRAVITY-TECHNICAL-HANDOVER-2026-12-11.md) §J. |
| H-02 | `components/dashboard/platform-workspace.tsx` is no longer used by any route; only `tests/components/dashboard-workspaces.test.tsx` imports it. | P2 | Leave it for now. Retire it with its test once no supported flow depends on it. |
| H-03 | Platform navy `#102C59` versus brand navy `#082A59`. | — | **Decided:** intentional; keep both. |
| H-04 | `platform.css` mockup literals (tints, font sizes, radii). | P3 | Tokenise gradually with visual comparison. |
| H-05 | Inline styles in `platform/pages/legal.tsx`. | P3 | Move them to `pa-` classes when that page is next edited. |
| H-06 | Two loading and error families: design-system `LoadingState` / `ResourceView` and Platform `Loading` / `FailureCallout`. | P3 | Intentional, one per foundation. Do not add a third. |
| H-07 | `platform_audit_event` has no index for category (`action_code`) or date filters. | P3 | Only when volume warrants it, as an approved additive migration: `(action_code, id)` and `(occurred_at, id)`. |
| H-08 | Some modules export symbols used only inside their own file. | P3 | Narrow these exports when the file is next edited. |
