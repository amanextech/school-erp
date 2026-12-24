"use client";

import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { useCountdown } from "@/components/auth/ui";
import {
  Button,
  DataTable,
  DetailList,
  FormField,
  Input,
  Notice,
  Section,
  StatusBadge,
} from "@/design-system";
import {
  acceptMyInvitation,
  listMyInvitations,
  requestInvitationCode,
  revealInvitation,
  type MyInvitation,
  type OtpRequested,
} from "@/lib/api/auth";
import { useCapabilities } from "@/lib/capabilities";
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

const accessGranted = (item: MyInvitation) =>
  `You now have access to ${item.organization_name} as ${item.role_name}.`;

/**
 * Invitations addressed to this account's own verified email or mobile number. Nothing is
 * granted until the person accepts here. A mobile invitation shows no institution or role
 * until a fresh code proves the number.
 */
export function MyInvitations({ onAccepted }: { onAccepted?: () => void }) {
  const { resource, retry, reload } = useResource(listMyInvitations, "my-invitations");
  const { retry: refreshSession } = useSession();
  const accepting = useAction();
  const [notice, setNotice] = useState("");

  function accepted(item: MyInvitation) {
    setNotice(accessGranted(item));
    refreshSession();
    onAccepted?.();
  }

  async function accept(item: MyInvitation) {
    setNotice("");
    const result = await accepting.run(() => acceptMyInvitation(item.id));
    if (result?.ok) accepted(item);
    reload();
  }

  return (
    <ResourceView resource={resource} onRetry={retry} label="Checking invitations">
      {(data) => {
        const byMobile = data.items.filter((item) => item.requires_mobile_code);
        const byEmail = data.items.filter((item) => !item.requires_mobile_code);
        if (data.items.length === 0 && !notice) return null;
        return (
          <Section title={byMobile.length ? "Your invitations" : "Invitations for your email address"}>
            {notice && <Notice tone="success">{notice}</Notice>}
            <ActionError
              failure={accepting.failure}
              forbidden="This invitation can no longer be accepted by this account."
            />
            {byMobile.map((item) => (
              <MobileInvitation
                key={item.id}
                invitation={item}
                onAccepted={(shown) => {
                  accepted(shown);
                  void reload();
                }}
              />
            ))}
            {byEmail.length > 0 && (
              <DataTable
                label="Invitations for your email address"
                rows={byEmail}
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
            )}
          </Section>
        );
      }}
    </ResourceView>
  );
}

function MobileInvitation({
  invitation,
  onAccepted,
}: {
  invitation: MyInvitation;
  onAccepted: (shown: MyInvitation) => void;
}) {
  const [sent, setSent] = useState<OtpRequested | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string>();
  // Present only after the server accepted the code.
  const [shown, setShown] = useState<MyInvitation | null>(null);
  const action = useAction();
  const capabilities = useCapabilities();
  const wait = useCountdown(sent?.resend_available_at);

  async function send() {
    const result = await action.run(() => requestInvitationCode(invitation.id));
    if (result?.ok) {
      setSent(result.data);
      setCode("");
      setShown(null);
    }
  }

  async function show(event: FormEvent) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code)) return setError("Enter the 6-digit code.");
    setError(undefined);
    const result = await action.run(() => revealInvitation(invitation.id, code));
    if (result?.ok) setShown(result.data);
  }

  async function accept() {
    if (!shown) return;
    const result = await action.run(() => acceptMyInvitation(invitation.id, code));
    if (result?.ok) onAccepted(shown);
  }

  return (
    <div className="space-y-3 rounded-card border border-line bg-surface p-4">
      <p>You have an invitation. Verify your number to see it.</p>
      <p className="text-sm text-secondary">Expires {formatDate(invitation.expires_at)}</p>
      {shown ? (
        <>
          <DetailList
            items={[
              ["Trust", shown.organization_name ?? "—"],
              ["Role", shown.role_name ?? "—"],
              ["Applies to", shown.scope_type === "SCHOOL" ? "One school" : "Whole Trust"],
            ]}
          />
          <Button variant="accent" disabled={action.pending} onClick={() => void accept()}>
            {action.pending ? "Accepting…" : "Accept invitation"}
          </Button>
        </>
      ) : sent ? (
        <form onSubmit={show} noValidate className="space-y-3">
          <Notice>A code was requested for your number. It can take a minute to arrive.</Notice>
          <FormField label="6-digit code" error={error}>
            {(props) => (
              <Input
                {...props}
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={code}
                onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
              />
            )}
          </FormField>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={action.pending}>
              Show invitation
            </Button>
            <Button disabled={action.pending || wait > 0} onClick={() => void send()}>
              {wait > 0 ? `Send again in ${wait}s` : "Send a new code"}
            </Button>
          </div>
        </form>
      ) : !capabilities.loading && !capabilities.mobile ? (
        <Notice>
          Text message verification is not available right now, so this invitation cannot be
          opened yet.
        </Notice>
      ) : (
        <Button
          variant="primary"
          disabled={action.pending || !capabilities.mobile}
          onClick={() => void send()}
        >
          Send a code to my number
        </Button>
      )}
      <ActionError failure={action.failure} />
    </div>
  );
}
