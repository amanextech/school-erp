"use client";

import Link from "next/link";
import { useState } from "react";

import { ConfirmDialog } from "@/components/api-states";
import { Button, DataTable, EmptyState, StatusBadge, linkClass } from "@/design-system";
import {
  pageSchools,
  revokeRoleAssignment,
  type Member,
  type Role,
  type RoleAssignment,
} from "@/lib/api/organizations";
import { formatDate, isPast } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";
import { useTrust } from "./trust-shell";

function assignmentState(assignment: RoleAssignment) {
  if (assignment.status !== "ACTIVE") return "WITHDRAWN";
  if (assignment.ends_at && isPast(assignment.ends_at)) return "EXPIRED";
  if (!isPast(assignment.starts_at)) return "SCHEDULED";
  return "ACTIVE";
}

export function AssignmentTable({
  trustId,
  assignments,
  roles,
  members,
  readOnly = false,
  onChanged,
}: {
  trustId: number;
  assignments: RoleAssignment[];
  roles: Role[];
  /** Given when the list covers several people. */
  members?: Member[];
  readOnly?: boolean;
  onChanged: () => void;
}) {
  const [target, setTarget] = useState<RoleAssignment | null>(null);
  const { selectedSchool } = useTrust();
  const { can, holds, canSomewhere } = useAccess(trustId);
  // In the Trust workspace a School-scoped assignment is named, not numbered.
  const needsNames = canSomewhere("school.view") && assignments.some((a) => a.school_id !== null && a.school_id !== selectedSchool?.id);
  const schools = useResource(
    () =>
      needsNames
        ? pageSchools(trustId, 100, 0)
        : Promise.resolve({ ok: true as const, data: { items: [], total: 0, limit: 0, offset: 0 } }),
    `assignment-schools-${trustId}-${needsNames}`,
  );
  const schoolName = (id: number) =>
    selectedSchool?.id === id
      ? selectedSchool.name
      : (schools.resource.state === "ready" ? schools.resource.data.items.find((s) => s.id === id)?.display_name : undefined) ??
        `School ${id}`;
  const role = (assignment: RoleAssignment) => roles.find((item) => item.id === assignment.role_id);
  const roleName = (assignment: RoleAssignment) =>
    role(assignment)?.display_name ?? `Role ${assignment.role_id}`;
  const who = (assignment: RoleAssignment) =>
    members?.find((item) => item.membership_id === assignment.membership_id)?.login_email ??
    `Member ${assignment.membership_id}`;

  if (assignments.length === 0) return <EmptyState title="No role assignments" />;

  return (
    <>
      <DataTable
        label="Role assignments"
        rows={assignments}
        rowKey={(assignment) => assignment.id}
        columns={[
          ...(members
            ? [
                {
                  header: "Staff member",
                  cell: (item: RoleAssignment) => members.some((member) => member.membership_id === item.membership_id) ? (
                    <Link
                      href={`/trusts/${trustId}/staff/${item.membership_id}`}
                      className={linkClass}
                    >
                      {who(item)}
                    </Link>
                  ) : who(item),
                },
              ]
            : []),
          { header: "Role", cell: roleName },
          {
            header: "Applies to",
            nowrap: true,
            cell: (item) =>
              item.scope_type !== "SCHOOL"
                ? "Whole Trust"
                : schoolName(item.school_id!),
          },
          { header: "Status", cell: (item) => <StatusBadge status={assignmentState(item)} /> },
          {
            header: "From",
            nowrap: true,
            cell: (item) => formatDate(item.starts_at),
          },
          {
            header: "Until",
            nowrap: true,
            cell: (item) => (item.ends_at ? formatDate(item.ends_at) : "No end"),
          },
          {
            header: "Action",
            align: "right",
            cell: (item) => {
              if (item.status !== "ACTIVE") return "—";
              const assignedRole = role(item);
              if (readOnly || !assignedRole) return "-";
              if (assignedRole.is_system_role) {
                return (
                  <Link
                    href={`/trusts/${trustId}/administrators`}
                    className={linkClass}
                  >
                    Manage as Super Admin
                  </Link>
                );
              }
              // Taking a role away needs the same authority as giving it.
              if (
                !can("role.assign", item.school_id) ||
                !holds(assignedRole.permissions, item.school_id)
              ) {
                return "—";
              }
              return (
                <Button
                  variant="subtle"
                  aria-label={`Withdraw ${roleName(item)}${members ? ` from ${who(item)}` : ""}`}
                  onClick={() => setTarget(item)}
                >
                  Withdraw
                </Button>
              );
            },
          },
        ]}
      />
      {target && (
        <ConfirmDialog
          title="Withdraw role?"
          confirmLabel="Withdraw role"
          danger
          forbidden="You can only withdraw roles whose permissions you hold yourself."
          action={() => revokeRoleAssignment(trustId, target.id, target.row_version)}
          onConflict={onChanged}
          onClose={() => setTarget(null)}
          onDone={() => {
            setTarget(null);
            onChanged();
          }}
        >
          <p>
            <strong>{members ? who(target) : "This member"}</strong> will lose the role{" "}
            <strong>{roleName(target)}</strong> immediately. The history is kept.
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}
