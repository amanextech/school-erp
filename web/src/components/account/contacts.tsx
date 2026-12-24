"use client";

import { useState, type FormEvent } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { OtpStep } from "@/components/auth/ui";
import { mobileError } from "@/lib/identifier";
import { Badge, Button, Card, DetailList, FormField, Input, Notice, StatusBadge } from "@/design-system";
import {
  getContacts,
  linkContact,
  removeContact,
  verifyContact,
  type ContactStatus,
  type OtpRequested,
} from "@/lib/api/auth";
import { useCapabilities } from "@/lib/capabilities";
import { emailError } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { FreshnessNote } from "./reauth";

export function Contacts() {
  const { resource, reload, retry } = useResource(getContacts, "contacts");
  const { status } = useSession();
  const me = status.state === "ready" ? status.me : null;
  // An address on the account that has not been proved yet: shown, and labelled as such.
  const unverifiedEmail = me && !me.user.email_verified ? me.user.login_email : null;
  const [removing, setRemoving] = useState<"EMAIL" | "SMS" | null>(null);
  const [removed, setRemoved] = useState("");
  return (
    <div className="space-y-4">
      <FreshnessNote />
      <ResourceView resource={resource} onRetry={retry} label="Loading contact details">
        {(contacts) => (
          <>
            {removed && <Notice tone="success">{removed}</Notice>}
            <Card title="Contact details">
              <DetailList
                items={[
                  [
                    "Email",
                    contacts.has_verified_email ? (
                      <span className="flex flex-wrap items-center justify-end gap-2">
                        {contacts.masked_email} <StatusBadge status="ACTIVE" />
                        <Button variant="subtle" onClick={() => setRemoving("EMAIL")}>
                          Remove email
                        </Button>
                      </span>
                    ) : unverifiedEmail ? (
                      <span className="flex flex-wrap items-center justify-end gap-2">
                        {unverifiedEmail} <Badge tone="amber">Not verified</Badge>
                      </span>
                    ) : (
                      "None verified"
                    ),
                  ],
                  [
                    "Mobile",
                    contacts.has_verified_mobile ? (
                      <span className="flex flex-wrap items-center justify-end gap-2">
                        {contacts.masked_mobile} <StatusBadge status="ACTIVE" />
                        <Button variant="subtle" onClick={() => setRemoving("SMS")}>
                          Remove mobile
                        </Button>
                      </span>
                    ) : (
                      "None verified"
                    ),
                  ],
                ]}
              />
              <p className="mt-3 text-sm text-secondary">
                A verified email or mobile lets you sign in with a code and confirm your identity.
                Each can belong to one account only.
              </p>
            </Card>
            <Link_ channel="EMAIL" contacts={contacts} onLinked={reload} />
            <Link_ channel="SMS" contacts={contacts} onLinked={reload} />
            {removing && (
              <ConfirmDialog
                title={removing === "EMAIL" ? "Remove your email address?" : "Remove your mobile number?"}
                confirmLabel="Remove"
                danger
                action={() => removeContact(removing)}
                onClose={() => setRemoving(null)}
                onDone={() => {
                  setRemoved(
                    removing === "EMAIL"
                      ? "Your email address was removed."
                      : "Your mobile number was removed.",
                  );
                  setRemoving(null);
                  void reload();
                }}
              >
                <p>
                  You will no longer be able to sign in, confirm your identity or recover your
                  account with it. The server refuses if this would lock you out.
                </p>
              </ConfirmDialog>
            )}
          </>
        )}
      </ResourceView>
    </div>
  );
}

function Link_({
  channel,
  contacts,
  onLinked,
}: {
  channel: "EMAIL" | "SMS";
  contacts: ContactStatus;
  onLinked: () => Promise<void>;
}) {
  const email = channel === "EMAIL";
  const noun = email ? "email address" : "mobile number";
  const has = email ? contacts.has_verified_email : contacts.has_verified_mobile;
  const [target, setTarget] = useState("");
  const [error, setError] = useState<string>();
  const [requested, setRequested] = useState<OtpRequested | null>(null);
  const { pending, failure, run } = useAction();
  const capabilities = useCapabilities();
  const offered = email ? capabilities.email : capabilities.mobile;

  // A conflict with another account is only ever reported when the code is verified.
  async function send() {
    const result = await run(() => linkContact(channel, target.trim(), has));
    if (result?.ok) setRequested(result.data);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = email ? emailError(target) : mobileError(target);
    setError(problem);
    if (!problem) await send();
  }

  return (
    <Card title={has ? `Change your ${noun}` : `Add ${email ? "an" : "a"} ${noun}`}>
      {!requested && !capabilities.loading && !offered ? (
        <Notice>
          {has ? "Changing" : "Adding"} {email ? "an email address" : "a mobile number"} is not
          available right now.
        </Notice>
      ) : requested ? (
        <OtpStep
          requested={requested}
          destinationLabel={target.trim()}
          promise="sent"
          verifyLabel="Verify"
          onVerify={async (code) => {
            const result = await verifyContact(channel, target.trim(), code, has);
            if (result.ok) {
              setRequested(null);
              setTarget("");
              await onLinked();
            }
            return result;
          }}
          onResend={() => linkContact(channel, target.trim(), has)}
          onBack={() => setRequested(null)}
        />
      ) : (
        <form onSubmit={submit} noValidate className="space-y-4">
          <FormField
            label={email ? "Email address" : "Mobile number"}
            error={error}
            hint={email ? undefined : "Include the country code, for example +91."}
          >
            {(props) => (
              <Input
                {...props}
                type={email ? "email" : "tel"}
                value={target}
                onChange={(event) => setTarget(event.target.value)}
              />
            )}
          </FormField>
          <ActionError failure={failure} />
          <Button type="submit" variant="primary" disabled={pending || !offered}>
            {pending ? "Sending code…" : "Send a verification code"}
          </Button>
        </form>
      )}
    </Card>
  );
}
