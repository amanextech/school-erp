"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { BackLink, Badge, Button, Card, DetailList, Notice, Section, StatusBadge, linkClass } from "@/design-system";
import { getMember,
  restoreMember,
  suspendMember, listRoleAssignments, pageSchools, type RoleAssignment } from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { AccessHeld, RemovalImpact, SchoolDeparture } from "../access/access-held";
import { MemberAccess } from "../access/member-access";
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
  const { trust, selectedSchool } = useTrust();
  const { membershipId } = useParams<{ membershipId: string }>();
  const id = Number(membershipId);
  const { can, membership, schoolsWith } = useAccess(trust.id);
  const { isSchoolWorkspace, schoolId } = useSchoolScope(trust.id);
  const listSchools = !isSchoolWorkspace && can("school.view");
  const schoolList = useResource(
    () =>
      listSchools
        ? pageSchools(trust.id, 100, 0)
        : Promise.resolve({ ok: true as const, data: { items: [], total: 0, limit: 0, offset: 0 } }),
    `member-schools-${trust.id}-${listSchools}`,
  );
  const schoolNames = new Map<number, string>(
    schoolList.resource.state === "ready" ? schoolList.resource.data.items.map((s) => [s.id, s.display_name]) : [],
  );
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
  const [changingStatus, setChangingStatus] = useState(false);
  const [message, setMessage] = useState("");
  /** Rises after every change to this person's access, so effective access is asked again. */
  const [version, setVersion] = useState(0);
  const changed = () => setVersion((current) => current + 1);

  const refresh = () => {
    void member.reload();
    void access.reload();
  };
  const schoolIds = (assignments: RoleAssignment[]) => [
    ...new Set(assignments.flatMap((a) => (a.status === "ACTIVE" && a.school_id !== null ? [a.school_id] : []))),
  ];
  const leavableSchools = (assignments: RoleAssignment[]) =>
    schoolIds(assignments).map((school) => ({
      id: school,
      name: school === selectedSchool?.id ? selectedSchool.name : (schoolNames.get(school) ?? `School ${school}`),
    }));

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
                  <span className="flex flex-wrap gap-2">
                    {membership?.membership_id !== record.membership_id && (
                      <Button variant="secondary" onClick={() => setChangingStatus(true)}>
                        {record.membership_status === "ACTIVE" ? "Suspend member" : "Restore member"}
                      </Button>
                    )}
                    <Button variant="danger" onClick={() => setRemoving(true)}>
                      Remove member
                    </Button>
                  </span>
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
                    onChanged={() => {
                      changed();
                      void access.reload();
                    }}
                  />
                )}
              </ResourceView>
            </Section>
            )}

            {canViewRoles && record.membership_status !== "REVOKED" && (
              <MemberAccess
                organizationId={trust.id}
                membershipId={record.membership_id}
                personName={record.login_email ?? `Member ${record.membership_id}`}
                schoolId={isSchoolWorkspace ? schoolId : undefined}
                assignments={access.resource.state === "ready" ? access.resource.data.assignments : []}
                roles={access.resource.state === "ready" ? access.resource.data.roles : []}
                version={version}
                onChanged={changed}
              />
            )}

            {canViewRoles && record.membership_status !== "REVOKED" && access.resource.state === "ready" && (
              <SchoolDeparture
                organizationId={trust.id}
                membershipId={record.membership_id}
                personName={record.login_email ?? `Member ${record.membership_id}`}
                schools={leavableSchools(access.resource.data.assignments)}
                roles={access.resource.data.roles}
                onRemoved={(schoolName) => {
                  setMessage(`Removed from ${schoolName}.`);
                  changed();
                  refresh();
                }}
              />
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
                  changed();
                  void access.reload();
                }}
              />
            )}
            {changingStatus && (
              <ConfirmDialog
                title={record.membership_status === "ACTIVE" ? "Suspend this member?" : "Restore this member?"}
                confirmLabel={record.membership_status === "ACTIVE" ? "Suspend" : "Restore"}
                danger={record.membership_status === "ACTIVE"}
                forbidden="You don’t have permission to do this. You need membership management and every permission they hold."
                action={() =>
                  (record.membership_status === "ACTIVE" ? suspendMember : restoreMember)(
                    trust.id,
                    record.membership_id,
                    record.row_version,
                  )
                }
                onClose={() => setChangingStatus(false)}
                onDone={() => {
                  setChangingStatus(false);
                  void member.reload();
                }}
                onConflict={() => void member.reload()}
              >
                <p>
                  {record.membership_status === "ACTIVE"
                    ? "Their access to this Trust stops at once. Role assignments and records are kept, and nothing is removed."
                    : "Roles and other access that are still valid apply again, including in a session they still have open. Anything revoked or expired stays so."}
                </p>
              </ConfirmDialog>
            )}
            {removing && (
              <RemoveMemberDialog
                member={record}
                held={
                  <>
                    <RemovalImpact organizationId={trust.id} membershipId={record.membership_id} />
                    {canViewRoles && access.resource.state === "ready" && (
                      <AccessHeld
                        organizationId={trust.id}
                        membershipId={record.membership_id}
                        roles={access.resource.data.roles}
                      />
                    )}
                  </>
                }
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
