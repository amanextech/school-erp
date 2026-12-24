"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, useAction } from "@/components/api-states";
import { Button, DataTable, EmptyState, StatusBadge } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import type { Invitation, Role } from "@/lib/api/organizations";
import { formatDate, isPast } from "@/lib/format";

export function invitationState(invitation: Invitation) {
  if (invitation.status === "REVOKED") return "WITHDRAWN";
  if (invitation.status === "PENDING" && isPast(invitation.expires_at)) return "EXPIRED";
  return invitation.status;
}

/** The address or number an invitation was made for. */
export const invitationContact = (invitation: Invitation) =>
  invitation.invited_email ?? invitation.invited_mobile ?? "—";

// Recording an invitation queues a notice; it does not show that anything arrived.
export const INVITATION_CREATED = (contact: string) =>
  `Invitation recorded for ${contact}. A notice is queued where messaging is set up, which does not mean it has arrived. They can activate an account or sign in, then accept it.`;

export function InvitationTable({
  label,
  invitations,
  roles,
  canRevoke,
  revoke,
  forbidden,
  onChanged,
  resend,
}: {
  label: string;
  invitations: Invitation[];
  /** Given for staff invitations, to name the role offered. */
  roles?: Role[];
  canRevoke: boolean;
  revoke: (invitationId: number) => Promise<ApiResult<Invitation>>;
  forbidden: string;
  /** Called after a change; `message` says what happened, so no earlier notice lingers. */
  onChanged: (message?: string) => void;
  /** Sends the notice again; the server limits who may, and how often. */
  resend?: (invitationId: number) => Promise<ApiResult<Invitation>>;
}) {
  const [target, setTarget] = useState<Invitation | null>(null);
  const sending = useAction();

  async function sendAgain(item: Invitation) {
    if (!resend) return;
    const result = await sending.run(() => resend(item.id));
    if (result?.ok) onChanged(`The notice for ${invitationContact(item)} was queued to be sent again.`);
  }

  if (invitations.length === 0) return <EmptyState title="No invitations" />;

  return (
    <>
      <ActionError failure={sending.failure} forbidden={forbidden} />
      <DataTable
        label={label}
        rows={invitations}
        rowKey={(invitation) => invitation.id}
        columns={[
          {
            header: invitations.some((item) => item.invited_mobile) ? "Email or mobile" : "Email",
            cell: (item) => invitationContact(item),
          },
          ...(roles
            ? [
                {
                  header: "Role",
                  cell: (item: Invitation) =>
                    `${roles.find((role) => role.id === item.role_id)?.display_name ?? `Role ${item.role_id}`}${item.scope_type === "SCHOOL" ? " (one school)" : ""}`,
                },
              ]
            : []),
          { header: "Status", cell: (item) => <StatusBadge status={invitationState(item)} /> },
          { header: "Expires", cell: (item) => formatDate(item.expires_at), nowrap: true },
          {
            header: "Action",
            align: "right",
            cell: (item) =>
              item.status === "PENDING" && canRevoke ? (
                <span className="flex flex-wrap justify-end gap-2">
                  {resend && invitationState(item) === "PENDING" && (
                    <Button
                      variant="subtle"
                      disabled={sending.pending}
                      aria-label={`Send invitation again to ${invitationContact(item)}`}
                      onClick={() => void sendAgain(item)}
                    >
                      Send again
                    </Button>
                  )}
                  <Button
                    variant="subtle"
                    aria-label={`Withdraw invitation for ${invitationContact(item)}`}
                    onClick={() => setTarget(item)}
                  >
                    Withdraw
                  </Button>
                </span>
              ) : (
                "—"
              ),
          },
        ]}
      />
      {target && (
        <ConfirmDialog
          title="Withdraw invitation?"
          confirmLabel="Withdraw invitation"
          danger
          forbidden={forbidden}
          action={() => revoke(target.id)}
          onConflict={() => onChanged("")}
          onClose={() => setTarget(null)}
          onDone={() => {
            setTarget(null);
            onChanged(`The invitation for ${invitationContact(target)} was withdrawn.`);
          }}
        >
          <p>
            The invitation for <strong>{invitationContact(target)}</strong> will no longer be usable.
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}
