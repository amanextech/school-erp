# School Foundation 002 closure

## Permission migration decision

`backend/migrations/candidates/0022_school_invitation_permission.py` is inactive. The historical source under `versions/` stays intact while applied status is unknown. **Do not run the active legacy 0022, including indirectly through upgrade head, as part of this closeout.** Verify `alembic_version` in every relevant environment and inventory current grants, role assignments and pending invitations first.

- If wholly unapplied, review the candidate in a disposable MariaDB at exactly 0021. Under separate approval, substitute it for the active 0022 so the head has one copy. Provide Alembic `-x school_0022_unapplied=confirmed` and `-x school_admin_targets=organization_id:role_id[,organization_id:role_id]` from the approved inventory. Use `none` explicitly for protected-role-only catalogue seeding. These are review parameters, not authorization to run a persistent migration.
- If applied anywhere relevant, preserve the historical migration. Compare the applied grants and audit records to the approved inventory. Prepare the forward corrective revision only from the resulting evidence. Do not revoke a role permission solely because its role code matched the original migration.
- Candidate additions: the `membership.invite_school` catalogue entry, missing `membership.invite_school` grants on canonical protected `TENANT_SUPER_ADMIN` system roles, and missing `membership.invite_school` plus `role.assign` on explicitly approved eligible custom school administrator roles. Existing active and revoked rows are preserved and never counted as additions. No other custom roles are calculated from names or inferred from QA users.
- Run the candidate in an exclusive migration window with application writers quiesced. Validate the exact grants, recorded audit events, retries and failed-transaction rollback on MariaDB. Test pre-existing grants, revoked grants, unrelated roles, and approved targets with current or scheduled Trust assignments. Require a verified pre-migration backup and restore rehearsal before requesting approval to activate. Downgrade deliberately refuses before any write since no durable provenance identifies all grants safe to remove after activation.

## Functional acceptance

Existing accounts without a Trust membership and newly registered users accept using the verified invitation address in My invitations. An account already belonging to the Trust uses Role Assignments when staff membership in the selected school permits it. The Principal may ask the Trust administrator to arrange a cross-school affiliation through the existing broader-authority workflow. No duplicate membership or automatic transfer is introduced. The invitation action creates an in-app invitation and does not send email.

Approval detail accepts an optional school filter and still applies the existing server visibility checks. Unscoped historical own-request access follows the existing policy. `APPROVED_POLICIES` remains empty. School Campuses stays read-only, with current date-effective assignments only. No campus records are created for testing in persistent QA.

After the patch, verify School Profile edit/readback and stale versions, invitation and verified recipient acceptance, School role details, assignment/withdrawal, current campuses, and approval list/detail in authorized disposable services. Finish by validating the Principal, Trustee and Platform Owner journeys. Browser review of the previous patch established read/navigation behaviour only.
