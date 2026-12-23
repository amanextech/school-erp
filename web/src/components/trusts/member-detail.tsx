"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { BackLink, Badge, Button, Card, DetailList, Notice, Section, StatusBadge, linkClass } from "@/design-system";
import { getMember, listRoleAssignments } from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { AssignRoleDialog } from "./access-forms";
import { AssignmentTable } from "./assignment-table";
import {
  ADMINS_UNKNOWN,
  RemoveMemberDialog,
  loadRoleChoices,
  superAdminMemberships,
} from "./staff";
import { useSchoolScope, useTrust } from "./trust-shell";

export function MemberDetail() {
  const { trust } = useTrust();
  const { membershipId } = useParams<{ membershipId: string }>();
  const id = Number(membershipId);
  const { can, membership, schoolsWith } = useAccess(trust.id);
  const { isSchoolWorkspace, schoolId } = useSchoolScope(trust.id);
  const canViewRoles = can("role.view", schoolId);
  const canSeeAdmins = !isSchoolWorkspace && canViewRoles && can("membership.view");
  // The server never lets people give themselves a role.
  // Align with assignments.tsx: allow school-scoped role.assign when authorized for this school.
  const canAssign =
    (can("role.assign", schoolId) ||
      (schoolId === undefined && schoolsWith("role.assign").length > 0)) &&
    membership?.membership_id !== id;

  const member = useResource(async () => {
    const [record, admins] = await Promise.all([
      getMember(trust.id, id, schoolId),
      superAdminMemberships(trust.id, canSeeAdmins),
    ]);
    return record.ok
      ? {
          ok: true,
          data: { ...record.data, isSuperAdmin: admins.ids.has(id), adminsUnknown: admins.failed },
        }
      : record;
  }, `member-${trust.id}-${membershipId}-${schoolId}-${canSeeAdmins}`);

  const access = useResource(async () => {
    if (!canViewRoles) {
      return { ok: true, data: { assignments: [], roles: [], permissions: [] } };
    }
    const [assignments, choices] = await Promise.all([
      listRoleAssignments(trust.id, { membershipId: id, schoolId }),
      loadRoleChoices(trust.id, schoolId),
    ]);
    if (!assignments.ok) return assignments;
    if (!choices.ok) return choices;
    return { ok: true, data: { assignments: assignments.data, ...choices.data } };
  }, `member-access-${trust.id}-${membershipId}-${schoolId}-${canViewRoles}`);

  const [assigning, setAssigning] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [message, setMessage] = useState("");

  const refresh = () => {
    void member.reload();
    void access.reload();
  };

  return (
    <div className="space-y-6">
      <BackLink href={`/trusts/${trust.id}/staff`}>All staff</BackLink>
      {message && <Notice tone="success">{message}</Notice>}
      <ResourceView resource={member.resource} onRetry={member.retry}>
        {(record) => (
          <>
            {record.adminsUnknown && <Notice tone="warning">{ADMINS_UNKNOWN}</Notice>}
            <Section
              title={record.login_email ?? `Member ${record.membership_id}`}
              actions={
                !isSchoolWorkspace && can("membership.manage") &&
                record.membership_status !== "REVOKED" &&
                !record.isSuperAdmin ? (
                  <Button variant="danger" onClick={() => setRemoving(true)}>
                    Remove member
                  </Button>
                ) : undefined
              }
            >
              <Card>
                <DetailList
                  items={[
                    [
                      "Membership",
                      <span key="membership" className="flex flex-wrap gap-2">
                        <StatusBadge status={record.membership_status} />
                        {record.isSuperAdmin && <Badge tone="blue">Super Admin</Badge>}
                      </span>,
                    ],
                    ["Account", <StatusBadge key="account" status={record.account_status} />],
                    ["Joined", formatDateTime(record.joined_at)],
                    ...(record.revoked_at
                      ? [["Removed", formatDateTime(record.revoked_at)] as [string, string]]
                      : []),
                  ]}
                />
                {record.isSuperAdmin && (
                  <p className="mt-4 text-sm text-secondary">
                    To remove this member, first remove their Super Administrator role under{" "}
                    <Link
                      href={`/trusts/${trust.id}/administrators`}
                      className={linkClass}
                    >
                      Super Admins
                    </Link>
                    .
                  </p>
                )}
              </Card>
            </Section>

            {canViewRoles && (
            <Section
              title="Roles held"
              actions={
                canAssign ? (
                <Button
                  variant="primary"
                  disabled={
                    record.membership_status !== "ACTIVE" ||
                    record.account_status !== "ACTIVE" ||
                    access.resource.state !== "ready"
                  }
                  onClick={() => setAssigning(true)}
                >
                  Assign role
                </Button>
                ) : undefined
              }
            >
              <ResourceView resource={access.resource} onRetry={access.retry}>
                {(data) => (
                  <AssignmentTable
                    trustId={trust.id}
                    assignments={data.assignments}
                    roles={data.roles}
                    onChanged={() => void access.reload()}
                  />
                )}
              </ResourceView>
            </Section>
            )}

            {assigning && access.resource.state === "ready" && (
              <AssignRoleDialog
                organizationId={trust.id}
                schoolId={schoolId}
                members={[record]}
                fixed
                roles={access.resource.data.roles}
                permissions={access.resource.data.permissions}
                onClose={() => setAssigning(false)}
                onDone={() => {
                  setAssigning(false);
                  setMessage("Role assigned.");
                  void access.reload();
                }}
              />
            )}
            {removing && (
              <RemoveMemberDialog
                member={record}
                onClose={() => setRemoving(false)}
                onConflict={refresh}
                onDone={() => {
                  setRemoving(false);
                  setMessage("Member removed.");
                  refresh();
                }}
              />
            )}
          </>
        )}
      </ResourceView>
    </div>
  );
}
