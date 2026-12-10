"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { Button, DataTable, Notice, Section, StatusBadge } from "@/design-system";
import { acceptMyInvitation, listMyInvitations, type MyInvitation } from "@/lib/api/auth";
import { formatDate } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

const STATE_TEXT: Record<MyInvitation["state"], string> = {
  AVAILABLE: "Waiting for you",
  EXPIRED: "Expired",
  REVOKED: "Withdrawn",
  ACCEPTED: "Accepted",
  ORGANIZATION_INACTIVE: "Trust inactive",
};

/**
 * Invitations addressed to this account's own verified email. Nothing is granted until
 * the person accepts here; an unverified address sees none.
 */
export function MyInvitations({ onAccepted }: { onAccepted?: () => void }) {
  const { resource, retry, reload } = useResource(listMyInvitations, "my-invitations");
  const { retry: refreshSession } = useSession();
  const accepting = useAction();
  const [notice, setNotice] = useState("");

  async function accept(item: MyInvitation) {
    setNotice("");
    const result = await accepting.run(() => acceptMyInvitation(item.id));
    if (result?.ok) {
      setNotice(`You now have access to ${item.organization_name} as ${item.role_name}.`);
      refreshSession();
      onAccepted?.();
    }
    reload();
  }

  return (
    <ResourceView resource={resource} onRetry={retry} label="Checking invitations">
      {(data) =>
        data.items.length === 0 && !notice ? null : (
          <Section title="Invitations for your email address">
            {notice && <Notice tone="success">{notice}</Notice>}
            <ActionError
              failure={accepting.failure}
              forbidden="This invitation can no longer be accepted by this account."
            />
            <DataTable
              label="Invitations for your email address"
              rows={data.items}
              rowKey={(item) => item.id}
              columns={[
                { header: "Trust", cell: (item) => item.organization_name },
                {
                  header: "Role",
                  cell: (item) => `${item.role_name}${item.is_super_admin ? " (Super Administrator)" : ""}`,
                },
                { header: "Status", cell: (item) => <StatusBadge status={STATE_TEXT[item.state]} /> },
                { header: "Expires", cell: (item) => formatDate(item.expires_at), nowrap: true },
                {
                  header: "Action",
                  align: "right",
                  cell: (item) =>
                    item.state === "AVAILABLE" ? (
                      <Button
                        variant="accent"
                        disabled={accepting.pending}
                        aria-label={`Accept invitation to ${item.organization_name}`}
                        onClick={() => void accept(item)}
                      >
                        Accept
                      </Button>
                    ) : (
                      "—"
                    ),
                },
              ]}
            />
          </Section>
        )
      }
    </ResourceView>
  );
}
