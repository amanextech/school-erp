# Authorization architecture (through migration `0047` and `RBAC-DB-BE-REMEDIATION-001`)

Describes what the code does on 22 December 2026. Decisions: [ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md) (`DEC-RBAC-CLOSURE-001`). Catalogues: [RBAC-CATALOGUE.md](RBAC-CATALOGUE.md). API: [FOUNDATION-API-REFERENCE.md](FOUNDATION-API-REFERENCE.md).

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
Organization (tenant) isolation applies to every query. School-scoped authority never reaches another School. A School viewer sees access information only for the School's current members; Trust-level reasons are withheld from them. Campus and academic resources are checked against their School.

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

## 9. Verified and unresolved
- **Verified (developer):** behaviour changed by `RBAC-DB-BE-REMEDIATION-001`, on disposable MariaDB `11.8.10` at `0047`. Independent acceptance is not done.
- **Frontend dependencies:** no screens exist for delegation, overrides, SoD or inventory; `SCH-014` / `RISK-SF-010` stays open.
- **Limitations:** `RISK-RBAC-001` (no downgrade across `0044`); PO-17 has no database constraint; delegation checks add queries per delegation at resolution; audit filtering by member or role has no dedicated index.
