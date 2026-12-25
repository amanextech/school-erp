"use client";

import Link from "next/link";
import { useState, type ReactNode } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormField, Input, Notice, Section, Select, StatusBadge, linkClass } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import {
  listMemberInvitations,
  listMembers,
  listPermissions,
  listRoles,
  listSuperAdmins,
  revokeMember,
  resendInvitationNotice,
  revokeMemberInvitation,
  type Member,
  type Permission,
  type Role,
} from "@/lib/api/organizations";
import { formatDate } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { InviteDialog, assignableRoles, useGrantScopes } from "./access-forms";
import { INVITATION_CREATED, InvitationTable, invitationContact } from "./invitations";
import { useSchoolScope, useTrust } from "./trust-shell";

const PAGE = 25;

export const ADMINS_UNKNOWN =
  "Who is a Super Administrator could not be checked. The server still protects them.";

/** Membership ids holding the Super Administrator role, asked only where readable. */
export async function superAdminMemberships(organizationId: number, readable: boolean) {
  const result = readable ? await listSuperAdmins(organizationId) : null;
  return {
    ids: new Set(
      result?.ok
        ? result.data
            .filter((admin) => admin.assignment_status === "ACTIVE")
            .map((admin) => admin.membership_id)
        : [],
    ),
    failed: !!result && !result.ok,
  };
}

export async function loadRoleChoices(
  organizationId: number,
  schoolId?: number,
): Promise<ApiResult<{ roles: Role[]; permissions: Permission[] }>> {
  const [roles, permissions] = await Promise.all([
    listRoles(organizationId, schoolId),
    listPermissions(organizationId, schoolId),
  ]);
  if (!roles.ok) return roles;
  if (!permissions.ok) return permissions;
  return { ok: true, data: { roles: roles.data, permissions: permissions.data } };
}

export function RemoveMemberDialog({
  member,
  held,
  onClose,
  onDone,
  onConflict,
}: {
  member: Member;
  /** What the server records for them, shown before confirming. */
  held?: ReactNode;
  onClose: () => void;
  onDone: () => void;
  onConflict: () => void;
}) {
  return (
    <ConfirmDialog
      title="Remove staff member?"
      confirmLabel="Remove member"
      danger
      forbidden="You don’t have permission to remove this member. You need membership management and every permission they hold."
      action={() =>
        revokeMember(member.organization_id, member.membership_id, member.row_version)
      }
      onClose={onClose}
      onDone={onDone}
      onConflict={onConflict}
    >
      <p>
        <strong>{member.login_email}</strong> will lose access to this Trust, and all their role
        assignments here are withdrawn. Their account and history are kept.
      </p>
      {held}
    </ConfirmDialog>
  );
}

export function Staff() {
  const { trust } = useTrust();
  const { can, schoolsWith } = useAccess(trust.id);
  const { schoolId: schoolScopeId } = useSchoolScope(trust.id);
  const canManage = can("membership.manage");
  const canInviteSchool =
    !!schoolScopeId &&
    can("membership.invite_school", schoolScopeId) &&
    can("role.view", schoolScopeId) &&
    can("role.assign", schoolScopeId);
  const canInvite =
    (canManage && can("role.view") && (can("role.assign") || schoolsWith("role.assign").length > 0)) ||
    canInviteSchool;
  const canSeeAdmins = can("role.view") && can("membership.view");
  const canViewRoles = can("role.view", schoolScopeId);
  const members = useResource(async () => {
    const [list, admins] = await Promise.all([
      listMembers(trust.id, schoolScopeId),
      superAdminMemberships(trust.id, canSeeAdmins),
    ]);
    return list.ok
      ? { ok: true, data: { members: list.data, admins: admins.ids, adminsUnknown: admins.failed } }
      : list;
  }, `members-${trust.id}-${schoolScopeId ?? "all"}-${canSeeAdmins}`);
  const invitations = useResource(
    () => listMemberInvitations(trust.id, schoolScopeId),
    `member-invitations-${trust.id}-${schoolScopeId ?? "all"}`,
  );
  // Roles are only needed, and only readable, with role.view.
  const choices = useResource<{ roles: Role[]; permissions: Permission[] }>(
    async () =>
      canViewRoles
        ? loadRoleChoices(trust.id, schoolScopeId)
        : { ok: true, data: { roles: [], permissions: [] } },
    `role-choices-${trust.id}-${schoolScopeId ?? "all"}-${canViewRoles}`,
  );

  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("ACTIVE");
  const [page, setPage] = useState(0);
  const [target, setTarget] = useState<Member | null>(null);
  const [inviting, setInviting] = useState(false);
  const [message, setMessage] = useState("");

  const ready = choices.resource.state === "ready" ? choices.resource.data : null;
  const grantScopes = useGrantScopes(trust.id, ready?.permissions ?? [], schoolScopeId);
  const offerable = ready
    ? assignableRoles(ready.roles).filter((role) => {
        const where = grantScopes(role);
        return where.tenant || where.school;
      })
    : [];

  return (
    <div className="space-y-8">
      {message && <Notice tone="success">{message}</Notice>}
      <Section
        title="Staff members"
        description={
          schoolScopeId
            ? "Staff members assigned to your authorized school."
            : "People who belong to this Trust."
        }
      >
        <ResourceView resource={members.resource} onRetry={members.retry}>
          {({ members: list, admins, adminsUnknown }) => {
            const term = search.trim().toLocaleLowerCase();
            const matching = list.filter(
              (member) =>
                (!status || member.membership_status === status) &&
                (!term || (member.login_email ?? "").toLocaleLowerCase().includes(term)),
            );
            const last = Math.max(0, Math.ceil(matching.length / PAGE) - 1);
            const current = Math.min(page, last);
            return (
              <div className="space-y-3">
                {adminsUnknown && <Notice tone="warning">{ADMINS_UNKNOWN}</Notice>}
                <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
                  <FormField label="Search by email">
                    {(props) => (
                      <Input
                        {...props}
                        type="search"
                        value={search}
                        onChange={(event) => {
                          setSearch(event.target.value);
                          setPage(0);
                        }}
                      />
                    )}
                  </FormField>
                  <FormField label="Membership status">
                    {(props) => (
                      <Select
                        {...props}
                        value={status}
                        onChange={(event) => {
                          setStatus(event.target.value);
                          setPage(0);
                        }}
                      >
                        <option value="">All</option>
                        <option value="ACTIVE">Active</option>
                        <option value="SUSPENDED">Suspended</option>
                        <option value="REVOKED">Removed</option>
                      </Select>
                    )}
                  </FormField>
                </div>
                {matching.length === 0 ? (
                  <EmptyState title="No matching staff members" />
                ) : (
                  <DataTable
                    label="Staff members"
                    rows={matching.slice(current * PAGE, (current + 1) * PAGE)}
                    rowKey={(member) => member.membership_id}
                    columns={[
                      {
                        header: "Email",
                        cell: (member) => (
                          <>
                            <Link
                              href={`/trusts/${trust.id}/staff/${member.membership_id}`}
                              className={linkClass}
                            >
                              {member.login_email ?? `Member ${member.membership_id}`}
                            </Link>{" "}
                            {admins.has(member.membership_id) && (
                              <Badge tone="blue">Super Admin</Badge>
                            )}
                          </>
                        ),
                      },
                      {
                        header: "Status",
                        cell: (member) => <StatusBadge status={member.membership_status} />,
                      },
                      { header: "Joined", cell: (member) => formatDate(member.joined_at), nowrap: true },
                      {
                        header: "Action",
                        align: "right",
                        cell: (member) =>
                          member.membership_status === "REVOKED" ? (
                            "—"
                          ) : admins.has(member.membership_id) ? (
                            <Link
                              href={`/trusts/${trust.id}/administrators`}
                              className={linkClass}
                            >
                              Manage as Super Admin
                            </Link>
                          ) : !canManage ? (
                            "—"
                          ) : (
                            <Button
                              variant="subtle"
                              aria-label={`Remove ${member.login_email}`}
                              onClick={() => setTarget(member)}
                            >
                              Remove
                            </Button>
                          ),
                      },
                    ]}
                  />
                )}
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-secondary">
                  <span role="status">
                    {matching.length} of {list.length} members
                  </span>
                  {last > 0 && (
                    <span className="flex items-center gap-2">
                      <Button disabled={current === 0} onClick={() => setPage(current - 1)}>
                        Previous
                      </Button>
                      Page {current + 1} of {last + 1}
                      <Button disabled={current === last} onClick={() => setPage(current + 1)}>
                        Next
                      </Button>
                    </span>
                  )}
                </div>
              </div>
            );
          }}
        </ResourceView>
      </Section>

      <Section
        title="Staff invitations"
        description={schoolScopeId !== undefined
          ? "Invite eligible staff to this school. Invitees accept from My invitations after signing in with their verified email."
          : "Super Administrator invitations are managed under Super Admins."}
        actions={
          canInvite ? (
            <Button
              variant="primary"
              disabled={!offerable.length}
              onClick={() => setInviting(true)}
            >
              Invite staff member
            </Button>
          ) : undefined
        }
      >
        {canInvite && choices.resource.state === "failed" && (
          <Notice tone="warning">
            Inviting needs access to this Trust’s roles. {choices.resource.failure.message}
          </Notice>
        )}
        {canInviteSchool && ready && !offerable.length && (
          <Notice>No eligible school role is available. A Trust administrator can review the approved roles.</Notice>
        )}
        {canInvite && can("role.manage") && ready && !offerable.length && (
          <Notice>
            Create a role first, then invite staff into it.{" "}
            <Link href={`/trusts/${trust.id}/roles/new`} className="font-medium underline">
              Create a role
            </Link>
          </Notice>
        )}
        <ResourceView resource={invitations.resource} onRetry={invitations.retry}>
          {(list) => (
            <InvitationTable
              label="Staff invitations"
              invitations={list}
              roles={ready?.roles ?? []}
              canRevoke={canManage}
              revoke={(id) => revokeMemberInvitation(trust.id, id)}
              resend={(id) => resendInvitationNotice(trust.id, id)}
              forbidden="You don’t have permission to withdraw this invitation."
              onChanged={(note) => {
                setMessage(note ?? "");
                void invitations.reload();
              }}
            />
          )}
        </ResourceView>
      </Section>

      {inviting && ready && (
        <InviteDialog
          organizationId={trust.id}
          schoolId={schoolScopeId}
          staff={{ roles: offerable, permissions: ready.permissions }}
          onClose={() => setInviting(false)}
          onDone={(invitation) => {
            setInviting(false);
            setMessage(INVITATION_CREATED(invitationContact(invitation)));
            void invitations.reload();
          }}
        />
      )}

      {target && (
        <RemoveMemberDialog
          member={target}
          onClose={() => setTarget(null)}
          onConflict={() => void members.reload()}
          onDone={() => {
            setMessage(`${target.login_email} was removed.`);
            setTarget(null);
            void members.reload();
          }}
        />
      )}
    </div>
  );
}
