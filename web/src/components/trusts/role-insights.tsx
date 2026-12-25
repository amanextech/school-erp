"use client";

/** Who holds a role and how it has changed (RBAC-027), from the server's own records. */

import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, Section } from "@/design-system";
import {
  listMembers,
  listRoleAssignments,
  type Member,
  type Permission,
  type RoleAssignment,
} from "@/lib/api/organizations";
import { listAuthorizationAudit, type AuthorizationAuditEvent } from "@/lib/api/rbac";
import { formatDateTime } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { PermissionChanges } from "./role-permissions";

export type Holder = RoleAssignment & { name: string };

export const memberName = (member: Member | undefined, fallback: string) =>
  [member?.first_name, member?.last_name].filter(Boolean).join(" ") || member?.login_email || fallback;

/** Current and scheduled assignments of a role, with names where the viewer may read staff. */
export async function loadHolders(
  organizationId: number,
  roleId: number,
  { schoolId, readMembers }: { schoolId?: number; readMembers: boolean },
) {
  const [assignments, members] = await Promise.all([
    listRoleAssignments(organizationId, { roleId, schoolId }),
    readMembers ? listMembers(organizationId, schoolId) : null,
  ]);
  if (!assignments.ok) return { holders: null, members: [] as Member[] };
  const list = members?.ok ? members.data : [];
  const byId = new Map(list.map((m) => [m.membership_id, m]));
  return {
    members: list,
    holders: assignments.data
      .filter((a) => a.role_id === roleId && a.status === "ACTIVE" && a.effective_state !== "EXPIRED")
      .map((a): Holder => ({
        ...a,
        name: memberName(byId.get(a.membership_id), `Staff record ${a.membership_id}`),
      })),
  };
}

export const scopeName = (schoolId: number | null | undefined, schools: Map<number, string>) =>
  schoolId ? (schools.get(schoolId) ?? `School ${schoolId}`) : "Whole Trust";

export function RoleHolders({
  holders,
  schools,
}: {
  holders: Holder[] | null;
  schools: Map<number, string>;
}) {
  return (
    <Section title="People with this role">
      {holders === null ? (
        <EmptyState title="The list of people could not be loaded" />
      ) : holders.length === 0 ? (
        <EmptyState title="No one holds this role" />
      ) : (
        <DataTable
          label="People with this role"
          rows={holders}
          rowKey={(a) => a.id}
          columns={[
            {
              header: "Person",
              cell: (a) => (
                <>
                  {a.name}{" "}
                  {a.is_governing_principal && <Badge tone="blue">Governing Principal</Badge>}
                </>
              ),
            },
            { header: "Where", cell: (a) => scopeName(a.school_id, schools) },
            {
              header: "Until",
              cell: (a) => (a.ends_at ? formatDateTime(a.ends_at) : "No end date"),
              nowrap: true,
            },
          ]}
        />
      )}
    </Section>
  );
}

const ACTIONS: Record<string, string> = {
  "role.created": "Role created",
  "role.updated": "Details or status changed",
  "role.permissions_updated": "Permissions changed",
  "role.copied": "Copied from another role",
  "role.copied_from_template": "Created from a template",
  "role_assignment.created": "Role assigned",
  "role_assignment.revoked": "Assignment removed",
};

/** The permission codes a recorded change added and removed, when the record says so. */
function recordedPermissions(event: AuthorizationAuditEvent) {
  const value = event.changes_json?.permissions as unknown;
  if (Array.isArray(value)) return { added: value as string[], removed: [] as string[] };
  const change = value as { from?: string[]; to?: string[] } | undefined;
  if (!change?.from || !change.to) return null;
  return {
    added: change.to.filter((c) => !change.from!.includes(c)),
    removed: change.from.filter((c) => !change.to!.includes(c)),
  };
}

function HistoryList({
  organizationId,
  roleId,
  schoolId,
  members,
  permissions,
}: {
  organizationId: number;
  roleId: number;
  schoolId?: number;
  members: Member[];
  permissions: Permission[];
}) {
  const data = useResource(
    () => listAuthorizationAudit(organizationId, { roleId, schoolId, limit: 50 }),
    `role-history-${organizationId}-${roleId}-${schoolId ?? "all"}`,
  );
  const actor = (userId: number | null) =>
    userId === null
      ? "The system"
      : memberName(members.find((m) => m.user_id === userId), `User ${userId}`);
  return (
    <ResourceView resource={data.resource} onRetry={data.retry}>
      {({ items, total }) =>
        items.length === 0 ? (
          <EmptyState title="No recorded changes" />
        ) : (
          <>
            <ol className="space-y-2">
              {items.map((event) => {
                const change = recordedPermissions(event);
                return (
                  <li key={event.id} className="rounded-card border border-line bg-surface p-3 text-sm">
                    <div className="font-medium text-heading">
                      {ACTIONS[event.action_code] ?? event.action_code}
                      {event.outcome !== "SUCCESS" && <> ({event.outcome.toLowerCase()})</>}
                    </div>
                    <div className="text-xs text-secondary">
                      {formatDateTime(event.occurred_at)} · {actor(event.actor_user_id)}
                    </div>
                    {change && <PermissionChanges {...change} permissions={permissions} />}
                  </li>
                );
              })}
            </ol>
            {total > items.length && (
              <p className="text-xs text-secondary">
                Showing the latest {items.length} of {total} records.
              </p>
            )}
          </>
        )
      }
    </ResourceView>
  );
}

/** Loaded only when asked for. */
export function RoleHistory({ version, ...props }: Parameters<typeof HistoryList>[0] & { version: number }) {
  const [open, setOpen] = useState(false);
  return (
    <Section
      title="Change history"
      actions={
        <Button aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide history" : "Show history"}
        </Button>
      }
    >
      {/* A new version refetches the list without closing the panel. */}
      {open && <HistoryList key={version} {...props} />}
    </Section>
  );
}
