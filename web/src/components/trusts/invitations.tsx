"use client";

import { useState } from "react";

import { ConfirmDialog } from "@/components/api-states";
import { Button, DataTable, EmptyState, StatusBadge } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import type { Invitation, Role } from "@/lib/api/organizations";
import { formatDate, isPast } from "@/lib/format";

export function invitationState(invitation: Invitation) {
  if (invitation.status === "REVOKED") return "WITHDRAWN";
  if (invitation.status === "PENDING" && isPast(invitation.expires_at)) return "EXPIRED";
  return invitation.status;
}

export const INVITATION_CREATED = (email: string) =>
  `Invitation recorded for ${email}. No email is sent yet, so they have not received an invitation link.`;

export function InvitationTable({
  label,
  invitations,
  roles,
  canRevoke,
  revoke,
  forbidden,
  onChanged,
}: {
  label: string;
  invitations: Invitation[];
  /** Given for staff invitations, to name the role offered. */
  roles?: Role[];
  canRevoke: boolean;
  revoke: (invitationId: number) => Promise<ApiResult<Invitation>>;
  forbidden: string;
  onChanged: () => void;
}) {
  const [target, setTarget] = useState<Invitation | null>(null);

  if (invitations.length === 0) return <EmptyState title="No invitations" />;

  return (
    <>
      <DataTable
        label={label}
        rows={invitations}
        rowKey={(invitation) => invitation.id}
        columns={[
          { header: "Email", cell: (item) => item.invited_email },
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
                <Button
                  variant="subtle"
                  aria-label={`Withdraw invitation for ${item.invited_email}`}
                  onClick={() => setTarget(item)}
                >
                  Withdraw
                </Button>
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
          onConflict={onChanged}
          onClose={() => setTarget(null)}
          onDone={() => {
            setTarget(null);
            onChanged();
          }}
        >
          <p>
            The invitation for <strong>{target.invited_email}</strong> will no longer be usable.
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}
