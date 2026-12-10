"use client";

import { useRef, useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { OtpStep } from "@/components/auth/ui";
import { mobileError } from "@/lib/identifier";
import { Button, Card, DetailList, FormField, Input, StatusBadge } from "@/design-system";
import {
  getContacts,
  linkContact,
  verifyContact,
  type ContactStatus,
  type OtpRequested,
} from "@/lib/api/auth";
import { emailError } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { FreshnessNote, ReauthPanel } from "./reauth";

export function Contacts() {
  const { resource, reload, retry } = useResource(getContacts, "contacts");
  return (
    <div className="space-y-4">
      <FreshnessNote />
      <ResourceView resource={resource} onRetry={retry} label="Loading contact details">
        {(contacts) => (
          <>
            <Card title="Verified contact details">
              <DetailList
                items={[
                  [
                    "Email",
                    contacts.has_verified_email ? (
                      <span className="flex flex-wrap items-center justify-end gap-2">
                        {contacts.masked_email} <StatusBadge status="ACTIVE" />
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
  const [needsProof, setNeedsProof] = useState(false);
  const { pending, failure, run } = useAction();
  const retryAfterProof = useRef<() => void>(() => {});

  async function send() {
    const result = await run(() => linkContact(channel, target.trim()));
    if (result?.ok) {
      setRequested(result.data);
      setNeedsProof(false);
    } else if (result?.code === "REAUTHENTICATION_REQUIRED") {
      retryAfterProof.current = () => void send();
      setNeedsProof(true);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = email ? emailError(target) : mobileError(target);
    setError(problem);
    if (!problem) await send();
  }

  return (
    <Card title={has ? `Change your ${noun}` : `Add ${email ? "an" : "a"} ${noun}`}>
      {requested ? (
        <OtpStep
          requested={requested}
          destinationLabel={target.trim()}
          promise="sent"
          verifyLabel="Verify"
          onVerify={async (code) => {
            const result = await verifyContact(channel, target.trim(), code);
            if (result.ok) {
              setRequested(null);
              setTarget("");
              await onLinked();
            }
            return result;
          }}
          onResend={() => linkContact(channel, target.trim())}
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
          {failure?.code !== "REAUTHENTICATION_REQUIRED" && <ActionError failure={failure} />}
          <Button type="submit" variant="primary" disabled={pending}>
            {pending ? "Sending code…" : "Send a verification code"}
          </Button>
        </form>
      )}
      {needsProof && (
        <div className="mt-4">
          <ReauthPanel
            onDone={() => {
              setNeedsProof(false);
              retryAfterProof.current();
            }}
          />
        </div>
      )}
    </Card>
  );
}
