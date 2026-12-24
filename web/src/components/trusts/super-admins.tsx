"use client";

import { useState } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, Notice, Section, StatusBadge } from "@/design-system";
import {
  listSuperAdminInvitations,
  listSuperAdmins,
  resendInvitationNotice,
  revokeSuperAdmin,
  revokeSuperAdminInvitation,
  type SuperAdmin,
} from "@/lib/api/organizations";
import { formatDate, isPast } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { InviteDialog } from "./access-forms";
import { INVITATION_CREATED, InvitationTable, invitationContact } from "./invitations";
import { useTrust } from "./trust-shell";

const isEffective = (admin: SuperAdmin) =>
  admin.assignment_status === "ACTIVE" &&
  admin.membership_status === "ACTIVE" &&
  admin.account_status === "ACTIVE" &&
  (!admin.ends_at || !isPast(admin.ends_at));

function adminState(admin: SuperAdmin) {
  if (admin.assignment_status !== "ACTIVE") return "REVOKED";
  if (admin.membership_status !== "ACTIVE") return admin.membership_status;
  return admin.account_status;
}

export function SuperAdmins() {
  const { trust } = useTrust();
  const admins = useResource(() => listSuperAdmins(trust.id), `admins-${trust.id}`);
  const invitations = useResource(
    () => listSuperAdminInvitations(trust.id),
    `admin-invitations-${trust.id}`,
  );
  const [target, setTarget] = useState<SuperAdmin | null>(null);
  const [inviting, setInviting] = useState(false);
  const [message, setMessage] = useState("");

  // Only a current Super Administrator may change who is one. The list itself says
  // whether that is the signed-in member.
  const { membership } = useAccess(trust.id);
  const isSuperAdmin =
    admins.resource.state === "ready" &&
    admins.resource.data.some(
      (admin) => admin.membership_id === membership?.membership_id && isEffective(admin),
    );

  return (
    <div className="space-y-8">
      {message && <Notice tone="success">{message}</Notice>}
      <Section
        title="Super Administrators"
        description="Full authority over the Trust and all its schools. A Trust must always keep at least one."
      >
        <ResourceView resource={admins.resource} onRetry={admins.retry}>
          {(list) => {
            const effective = list.filter(isEffective);
            const onlyOne = effective.length === 1 ? effective[0] : null;
            const current = list.filter((admin) => admin.assignment_status === "ACTIVE");
            if (current.length === 0) {
              return (
                <EmptyState title="No Super Administrator">
                  A platform owner appoints the first one under Platform administration.
                </EmptyState>
              );
            }
            return (
              <div className="space-y-3">
                {onlyOne && (
                  <Notice tone="warning">
                    <strong>{onlyOne.login_email}</strong> is the only active Super Administrator
                    and cannot be removed. Add another first.
                  </Notice>
                )}
                <DataTable
                  label="Super Administrators"
                  rows={current}
                  rowKey={(admin) => admin.assignment_id}
                  columns={[
                    { header: "Email", cell: (admin) => admin.login_email ?? "—" },
                    { header: "Status", cell: (admin) => <StatusBadge status={adminState(admin)} /> },
                    { header: "Since", cell: (admin) => formatDate(admin.starts_at), nowrap: true },
                    {
                      header: "Action",
                      align: "right",
                      cell: (admin) =>
                        admin === onlyOne ? (
                          <Badge tone="amber">Protected: only one</Badge>
                        ) : !isSuperAdmin ? (
                          "—"
                        ) : (
                          <Button
                            variant="subtle"
                            aria-label={`Remove Super Administrator ${admin.login_email}`}
                            onClick={() => setTarget(admin)}
                          >
                            Remove
                          </Button>
                        ),
                    },
                  ]}
                />
              </div>
            );
          }}
        </ResourceView>
      </Section>

      <Section
        title="Super Administrator invitations"
        actions={
          isSuperAdmin ? (
            <Button variant="primary" onClick={() => setInviting(true)}>
              Invite Super Administrator
            </Button>
          ) : undefined
        }
      >
        <ResourceView resource={invitations.resource} onRetry={invitations.retry}>
          {(list) => (
            <InvitationTable
              label="Super Administrator invitations"
              invitations={list}
              canRevoke={isSuperAdmin}
              revoke={(id) => revokeSuperAdminInvitation(trust.id, id)}
              resend={(id) => resendInvitationNotice(trust.id, id)}
              forbidden="Only an active Super Administrator of this Trust can withdraw this."
              onChanged={(note) => {
                setMessage(note ?? "");
                void invitations.reload();
              }}
            />
          )}
        </ResourceView>
      </Section>

      {inviting && (
        <InviteDialog
          organizationId={trust.id}
          onClose={() => setInviting(false)}
          onDone={(invitation) => {
            setInviting(false);
            setMessage(INVITATION_CREATED(invitationContact(invitation)));
            void invitations.reload();
          }}
        />
      )}

      {target && (
        <ConfirmDialog
          title="Remove Super Administrator?"
          confirmLabel="Remove Super Administrator"
          danger
          forbidden="Only an active Super Administrator of this Trust can remove another."
          action={() => revokeSuperAdmin(trust.id, target.assignment_id, target.row_version)}
          onConflict={() => void admins.reload()}
          onClose={() => setTarget(null)}
          onDone={(removed) => {
            setTarget(null);
            setMessage(`${removed.login_email} is no longer a Super Administrator.`);
            void admins.reload();
          }}
        >
          <p>
            <strong>{target.login_email}</strong> will lose full authority over this Trust. They
            stay a staff member. If this is your own account, you may lose access immediately.
          </p>
        </ConfirmDialog>
      )}
    </div>
  );
}
