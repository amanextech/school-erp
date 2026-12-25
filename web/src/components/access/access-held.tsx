"use client";

/**
 * What the server records for a person before a consequential change (RBAC-021), and, apart from
 * it, the server's preview of what a removal would end. Neither is worked out in the browser.
 */

import { useState } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { Button, Section } from "@/design-system";
import { listRoleAssignments, previewMemberRemoval, removeSchoolStaff, type Role } from "@/lib/api/organizations";
import { listActingAuthority, listDelegations, listPermissionOverrides, type Delegation } from "@/lib/api/rbac";
import { listTeachingAssignments } from "@/lib/api/teaching";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

const OVER = new Set(["REVOKED", "EXPIRED"]);

export function AccessHeld({
  organizationId,
  membershipId,
  schoolId,
  roles,
}: {
  organizationId: number;
  membershipId: number;
  /** Only records naming this School; omitted for everything in the Trust. */
  schoolId?: number;
  roles: Role[];
}) {
  const { can } = useAccess(organizationId);
  const teachingVisible = schoolId !== undefined && can("teaching_assignment.view", schoolId);
  const data = useResource(async () => {
    const [assignments, overrides, delegations, acting, teaching] = await Promise.all([
      listRoleAssignments(organizationId, { membershipId, schoolId }),
      listPermissionOverrides(organizationId, membershipId, { schoolId }),
      listDelegations(organizationId, { schoolId }),
      schoolId === undefined ? null : listActingAuthority(organizationId, schoolId),
      teachingVisible ? listTeachingAssignments(organizationId, schoolId, { membershipId, limit: 100 }) : null,
    ]);
    const mine = (rows: Delegation[]) => rows.filter((row) => !OVER.has(row.effective_state));
    const delegated = delegations.ok
      ? mine(delegations.data.items).filter((d) => d.delegation_kind !== "ACTING_AUTHORITY")
      : [];
    return {
      ok: true as const,
      data: {
        // null: the server did not show this list to the signed-in person.
        roles: assignments.ok
          ? assignments.data
              .filter((a) => a.status === "ACTIVE" && (schoolId === undefined || a.school_id === schoolId))
              .map((a) => roles.find((r) => r.id === a.role_id)?.display_name ?? `Role #${a.role_id}`)
          : null,
        additions: overrides.ok
          ? overrides.data.items.filter((o) => o.effect === "ALLOW" && o.status === "ACTIVE").map((o) => o.permission_code)
          : null,
        received: delegations.ok
          ? delegated.filter((d) => d.recipient_membership_id === membershipId).map((d) => d.permission_code)
          : null,
        given: delegations.ok
          ? delegated.filter((d) => d.grantor_membership_id === membershipId).map((d) => d.permission_code)
          : null,
        // Read apart from delegations: one failing must not look like the other being empty.
        acting:
          acting === null
            ? undefined
            : acting.ok
              ? mine(acting.data.items)
                  .filter((d) => d.recipient_membership_id === membershipId || d.grantor_membership_id === membershipId)
                  .map((d) => d.permission_code)
              : null,
        teaching: teaching?.ok
          ? teaching.data.items.filter((t) => t.state === "CURRENT" || t.state === "SCHEDULED").length
          : null,
      },
    };
  }, `held-${organizationId}-${membershipId}-${schoolId ?? "all"}-${roles.length}`);

  const line = (label: string, values: string[] | null) => (
    <li>
      <span className="font-medium">{label}:</span>{" "}
      {values === null ? "could not be shown to you" : values.length ? values.join(", ") : "none"}
    </li>
  );

  return (
    <ResourceView resource={data.resource} onRetry={data.retry} label="Loading what this person holds">
      {(held) => (
        <ul aria-label="Access currently recorded" className="space-y-1 text-sm [overflow-wrap:anywhere]">
          {line("Roles", held.roles)}
          {line("Personal additions", held.additions)}
          {line("Delegated to them", held.received)}
          {line("Delegated by them", held.given)}
          {held.acting !== undefined && line("Acting authority", held.acting)}
          {schoolId !== undefined && (
            <li>
              <span className="font-medium">Teaching assignments:</span> {held.teaching ?? "not shown to you"}
            </li>
          )}
        </ul>
      )}
    </ResourceView>
  );
}

export function RemovalImpact({
  organizationId,
  membershipId,
  schoolId,
}: {
  organizationId: number;
  membershipId: number;
  schoolId?: number;
}) {
  const data = useResource(
    () => previewMemberRemoval(organizationId, membershipId, schoolId),
    `removal-impact-${organizationId}-${membershipId}-${schoolId ?? "all"}`,
  );
  const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
  return (
    <ResourceView resource={data.resource} onRetry={data.retry} label="Previewing the removal">
      {(impact) => (
        <div className="space-y-1 text-sm">
          <p>
            <span className="font-medium">Removing now would end:</span>{" "}
            {count(impact.role_assignments, "role assignment")}, {count(impact.personal_additions, "personal addition")},{" "}
            {count(impact.delegations, "delegation")} and {count(impact.teaching_assignments, "teaching assignment")}.
          </p>
          {impact.blockers.length > 0 && (
            <ul aria-label="Why this would be refused" className="list-disc pl-5 text-danger">
              {impact.blockers.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          )}
          <p className="text-xs text-secondary">The server checks again when you confirm.</p>
        </div>
      )}
    </ResourceView>
  );
}

export function SchoolDeparture({
  organizationId,
  membershipId,
  personName,
  schools,
  roles,
  onRemoved,
}: {
  organizationId: number;
  membershipId: number;
  personName: string;
  /** Schools where this person holds a School role. */
  schools: { id: number; name: string }[];
  roles: Role[];
  onRemoved: (schoolName: string) => void;
}) {
  const { can, membership } = useAccess(organizationId);
  const [leaving, setLeaving] = useState<{ id: number; name: string } | null>(null);
  const offered = schools.filter(
    (s) =>
      membership?.membership_id !== membershipId &&
      (can("membership.remove_school", s.id) || can("membership.manage", s.id)) &&
      can("role.assign", s.id),
  );
  if (offered.length === 0) return null;

  return (
    <Section
      title="Leaving a School"
      description="Ends this person’s access at one School. Access at other Schools is not changed, and nothing moves to another School automatically."
    >
      <div className="flex flex-wrap gap-2">
        {offered.map((s) => (
          <Button key={s.id} variant="danger" onClick={() => setLeaving(s)}>
            Remove from {s.name}
          </Button>
        ))}
      </div>
      {leaving && (
        <ConfirmDialog
          title={`Remove from ${leaving.name}?`}
          confirmLabel="Remove from School"
          danger
          forbidden="You don’t have permission to remove this person from the School."
          action={() => removeSchoolStaff(organizationId, leaving.id, membershipId)}
          onClose={() => setLeaving(null)}
          onDone={() => {
            setLeaving(null);
            onRemoved(leaving.name);
          }}
        >
          <p>
            <strong>{personName}</strong>’s roles, personal additions, delegations and teaching assignments at{" "}
            {leaving.name} end. History is kept. A transfer to another School needs new role assignments there.
          </p>
          <RemovalImpact organizationId={organizationId} membershipId={membershipId} schoolId={leaving.id} />
          <AccessHeld organizationId={organizationId} membershipId={membershipId} schoolId={leaving.id} roles={roles} />
        </ConfirmDialog>
      )}
    </Section>
  );
}
