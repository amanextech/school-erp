# Authorization architecture (through migration `0047` and `RBAC-DB-CLOSURE-001`)

Describes what the code does on 23 December 2026. Decisions: [ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md) (`DEC-RBAC-CLOSURE-001`). Catalogues: [RBAC-CATALOGUE.md](RBAC-CATALOGUE.md). API: [FOUNDATION-API-REFERENCE.md](FOUNDATION-API-REFERENCE.md).

## 1. Model
| Concept | Storage | Migration |
|---|---|---|
| Permission (127 codes) | `permission` | up to `0044` |
| Institution role and its permissions | `role`, `role_permission` | foundation |
| Product role template (8, read-only) | `role_template`, `role_template_permission` | `0044` |
| Role assignment (Trust or School scope, optional validity, governing-Principal marker) | `role_assignment` | foundation |
| Individual ALLOW or DENY, down to a resource | `user_permission_override` | `0045` |
| Separation-of-duties rule | `rbac_sod_rule` | `0045` |
| Delegation (general, acting, approval) | `permission_delegation` | `0046` |
| Module entitlement | `module_catalogue`, `organization_module_entitlement` | `0047` |
| Trust and School ownership, Campus | `organization`, `school`, `campus` | foundation |
| Institutional membership | `organization_membership`, `user_account` | `0003` |
| Source of time-limited authority | `delegation_source` | `0004` |
| Sessions and selected workspace | `auth_session`, `workspace_context` | `0006`, `0026` |
| Approval rules, requests, decisions | `approval_policy_rule`, `approval_request`, `approval_decision` | `0018`, `0029`; delegation link `0046` |
| Campus administration grant | `campus_administrator` | `0026` |
| Authorization clock marks | `authorization_clock` | `0035` |
| Audit and security records | `audit_event`, `security_event`, `platform_audit_event`, `platform_security_event` | `0004` onward |

A Trust and a standalone School are both `organization` rows (`organization_type`); a School belongs to one organization.

A template is copied to make an institution role; the role then lives independently and records its provenance. Designation (a governance appointment's title), institutional responsibility and authorization are separate: **no authorization decision reads a role name or designation.**

## 2. Resolution (`authz/access.py`)
Permissions are read from the database for each operation; there is no permission cache. So a change takes effect on the person's next request. A browser may show stale controls until it reloads its access, but the server decides.

1. Requires an active account (not under emergency suspension), active membership and active organization.
2. Role permissions from assignments in force, on active roles.
3. Effective delegations and ALLOW overrides are added.
4. DENY overrides are applied last and win over every allow at their scope (a Trust DENY covers all Schools).
5. In a School context, Trust permissions that are School-applicable are inherited; an inactive School keeps view-only access.
6. Resource-level ALLOW and DENY apply only to that resource and are never presented as School-wide authority.

`independent_allows` excludes authority derived from delegation; governed approvals require it.

**Time.** Validity uses the authorization clock (`authz/clock.py`), not the database clock. Without a verified time, time-limited authority is not honoured.

## 3. Boundaries
The database holds cross-organization isolation with composite foreign keys on (`organization_id`, id) for Schools, memberships, roles, role permissions, assignments, overrides, delegations, approval records and audit rows. Organization (tenant) isolation applies to every query. School-scoped authority never reaches another School. A School viewer sees access information only for the School's current members; Trust-level reasons are withheld from them. Campus and academic resources are checked against their School.

## 4. Delegation, acting authority, approval authority
| Rule | General | Acting | Approval |
|---|---|---|---|
| Grantor holds `role.assign` and the code, independently | yes | yes | yes |
| Recipient is a current member of the School (School scope) | yes | yes | yes |
| Governed approval codes | refused | refused | only route |
| Needs an in-force governing Principal holding the code | no | yes | no |
| Needs an active approval rule with `allow_delegation` | no | no | yes |
| End date required | unless continuing | yes | per rule |
| Grants operational permission | yes | yes | no, decision authority only |
| Re-delegable | no | no | no |

Protected codes (`school_principal.manage`, `access_admin.manage`) are never delegated; `role.manage` and `role.assign` need `access_admin.manage`. A delegation is re-checked at every use: grantor standing, recipient status and association, School status, the Principal (acting), the approval rule and the recipient's DENY. Stored `status` is history; `effective_state` is `SCHEDULED`, `ACTIVE`, `INEFFECTIVE` (with `ineffective_reason`), `EXPIRED`, `REVOKED` or `UNVERIFIED_TIME`. Reading never changes a record.

**Revocation.** The original grantor while still associated, or a holder of independent `role.assign` at the target scope. A School-level administrator cannot revoke Trust-originated authority. Each revoke route accepts only its own kind (and School).

## 5. Safeguards
- **Ceiling:** nobody gives or removes a permission they do not hold at that scope; lasting grants use only authority without an end date.
- **Protected governance:** Trust Super Administrator and School Principal roles are changed only through their reserved permissions. One governing Principal per School at a time.
- **Separation of duties:** MANDATORY rules block assignment, override, delegation and role change; ADVISORY rules warn.
- **Last administrator:** a change that would leave an organization without one is rolled back; recovery goes through the platform recovery-case workflow with its own approvals.
- **Approvals:** requester cannot decide their own request; mandatory Trust rules take precedence over School rules; only `required_steps = 1` is executable.

## 6. Other authority pathways
- **CampusAdministrator:** a membership-to-Campus grant that adds two things, each only alongside a permission: managing a shared Campus's facilities (with `campus.manage` at a School using it), and linking that Campus to a School it is not yet linked with (with `campus_assignment.manage`). It is not a role permission and is listed as conditional authority.
- **Support access:** a platform operator acts on an institution only through a time-limited, revocable, audited support grant, limited to `SUPPORT_GRANTABLE` actions.
- **Platform roles:** separate tables and checks. A platform identity confers no institutional permission.

## 7. Module entitlement
Entitlement is independent of permission. Only `STUDENT_MANAGEMENT` is enforced, in `students/_scope.begin` and `students/lifecycle.py`. After expiry, reads and exports of history remain and writes stop; the listed consent, privacy and retention permissions stay usable. A restricted or revoked entitlement blocks. Stored role permissions are never removed. The effective-access APIs report availability beside the permission decision.

## 8. Enforcement locations and dependencies
| Location | Responsibility |
|---|---|
| `app/authz/access.py` | resolution |
| `app/authz/service.py` | roles, assignments, ceilings, Principal uniqueness, impact preview |
| `app/authz/overrides.py` | overrides, SoD, effective access and inventory |
| `app/authz/delegations.py` | delegation lifecycle and authorization audit |
| `app/organizations/` | role reads and lifecycle, membership, Campus |
| `app/approvals/service.py` | request and decision checks |
| `app/students/_scope.py`, `lifecycle.py` | Student permission and entitlement |
| `app/platform/`, support services | platform and support authority |

Depends on: authorization clock and its database marks; `UserAccount` and membership status; emergency suspension; School status.

## 9. What the database enforces and what the application enforces
**Database.** Composite organization foreign keys (section 3); one live membership per user and organization; one live assignment per membership, role and School; one live override per member, permission, scope and effect; scope-shape, period, status and revocation checks on assignments, overrides, delegations and entitlements; no self-delegation; a requester cannot be recorded as decider on `approval_request`; no onward rewind or delete of the authorization clock (triggers). The application and authority accounts have no `DELETE` or DDL; audit and security tables are insert-only to them; permission, template and module catalogues are read-only to them.

**Application only.** A direct write by an account that holds the privilege would not be stopped:

| Rule | Where |
|---|---|
| A School-owned role is assigned only at its School; a School role or template holds only School-applicable codes | `authz/service.py` |
| One governing Principal per School (`RISK-RBAC-004`) | `authz/service.py` |
| `resource_id` of an override or delegation exists and belongs to the School (no foreign key) | `authz/overrides.py`, `delegations.py` |
| Separation of duties; rule permission codes have no foreign key | `authz/overrides.py` |
| Ceilings, protected codes, last administrator | `authz/service.py`, `delegations.py` |
| A delegate cannot decide the delegator's own request | `authz/delegations.py` |
| Continuing delegations do not revive (PO-20); account deactivation is read from `platform_audit_event` | `authz/delegation_lapse.py` |
| Entitlement gating and overlap precedence (no unique live constraint) | `entitlements/service.py` |

Roles, assignments, overrides, delegations and entitlements are writable only by the authority account. Approval rules, requests and decisions are written by the application account.

## 10. Consumers and other checks
- **API:** route modules call services, which resolve permissions; the permission-to-operation mapping and its unresolved items are in the `RBAC-DB-BE-REMEDIATION-001-R1` evidence.
- **Frontend:** `web/src/lib/workspace.tsx` and `components/trusts/require.tsx` shape what is shown; `lib/api/rbac.ts` carries the RBAC calls. No screen uses delegation, override, SoD or effective-access calls, and `lib/entitlements.tsx` has no importer. The server decides in every case.
- **No authorization decision reads a role name or designation.** Protected identity is carried by `role.is_system_role` and `role_assignment.is_governing_principal`; platform identity has its own role table.
- **Separate by design, not duplicate engines:** platform roles, support grants, CampusAdministrator.
- **Differing definitions of School association:** delegation (PO-15) needs a School assignment; choosing a responsible officer for documents or a governance person also accepts a Trust-wide assignment.
- **Changes and sessions:** permission, membership and delegation changes do not revoke sign-in sessions; they apply at the next operation because nothing is cached.
- **Sign-in sessions** are revoked by account events (sign-out, password change or reset, deactivation, recovery).
- **Limits:** record scopes are Campus, department and academic year, for `campus.*`, `academic.view`/`manage` and `academic_calendar.manage` only; there is no class, section, subject or assigned-student scope (`004-F-01` defers department- and class-specific grants only). A delegation row carries one permission, so there is no whole-role delegation. See `RBAC-014` and `RBAC-016` in the `RBAC-DB-CLOSURE-001` report.
- **Grants:** on 23 December 2026 the 256 table and column privilege entries of the runtime accounts on `school_erp_dev` matched `infrastructure/grant-definitions.ps1` with no difference. The migrator account has full DML and is outside the application rules.

## 11. Verified and unresolved
- **Verified:** developer runs on disposable MariaDB `11.8.10` at `0047`, and `RBAC-INDEPENDENT-ACCEPTANCE-001` (23 December 2026, 137 targeted tests, accept with limitations). Product Owner acceptance is pending. Not run: complete regression, recovery drills, browser acceptance.
- **Frontend dependencies:** see section 10; `SCH-014` / `RISK-SF-010` stays open.
- **Limitations:** `RISK-RBAC-001` (no downgrade across `0044`); PO-17 has no database constraint; delegation checks add queries per delegation at resolution; audit filtering by member or role has no dedicated index.
