"use client";

/**
 * Confirming it is you again, for sensitive account changes. The server accepts one
 * proof: the password, or a code sent to the account's own verified email or mobile.
 * The destination is never typed here. Proof is valid for 15 minutes.
 */

import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { OtpStep } from "@/components/auth/ui";
import { Button, Card, Notice, PasswordField } from "@/design-system";
import {
  getContacts,
  reauthenticate,
  requestReauthOtp,
  type ContactStatus,
  type OtpRequested,
} from "@/lib/api/auth";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

export function FreshnessNote() {
  const { status } = useSession();
  if (status.state !== "ready") return null;
  const { reauth_fresh, reauth_expires_at } = status.me.session;
  return reauth_fresh ? (
    <Notice tone="success">
      Your identity was confirmed recently
      {reauth_expires_at ? `, until ${formatDateTime(reauth_expires_at)}` : ""}. You can make
      security changes now.
    </Notice>
  ) : (
    <Notice tone="warning">
      Security changes need you to confirm your identity first. You will be asked when you try.
    </Notice>
  );
}

export function ReauthPanel({ onDone }: { onDone: () => void }) {
  const { resource, retry } = useResource(getContacts, "reauth-contacts");
  return (
    <Card title="Confirm it is you">
      <ResourceView resource={resource} onRetry={retry} label="Loading confirmation options">
        {(contacts) => <Options contacts={contacts} onDone={onDone} />}
      </ResourceView>
    </Card>
  );
}

function Options({ contacts, onDone }: { contacts: ContactStatus; onDone: () => void }) {
  const { retry } = useSession();
  const [channel, setChannel] = useState<"EMAIL" | "SMS" | null>(null);
  const [requested, setRequested] = useState<OtpRequested | null>(null);
  const [password, setPassword] = useState("");
  const [missing, setMissing] = useState(false);
  const proof = useAction();
  const ask = useAction();

  function done() {
    retry(); // Re-read the session: it now reports the new freshness.
    onDone();
  }

  async function withPassword(event: FormEvent) {
    event.preventDefault();
    if (!password) return setMissing(true);
    setMissing(false);
    const result = await proof.run(() => reauthenticate({ password }));
    if (result?.ok) {
      setPassword("");
      done();
    }
  }

  async function sendCode(which: "EMAIL" | "SMS") {
    setChannel(which);
    const result = await ask.run(() => requestReauthOtp(which));
    if (result?.ok) setRequested(result.data);
    else setChannel(null);
  }

  if (channel && requested) {
    return (
      <OtpStep
        requested={requested}
        destinationLabel={channel === "EMAIL" ? "your verified email" : "your verified mobile"}
        verifyLabel="Confirm"
        onVerify={async (code) => {
          const result = await reauthenticate({ otp_channel: channel, otp_code: code });
          if (result.ok) done();
          return result;
        }}
        onResend={() => requestReauthOtp(channel)}
        onBack={() => {
          setChannel(null);
          setRequested(null);
        }}
      />
    );
  }

  return (
    <div className="space-y-4">
      <form onSubmit={withPassword} noValidate className="space-y-3">
        <PasswordField
          label="Your password"
          value={password}
          onChange={setPassword}
          error={missing ? "Enter your password." : undefined}
        />
        <ActionError failure={proof.failure} />
        <Button type="submit" variant="primary" disabled={proof.pending}>
          {proof.pending ? "Checking…" : "Confirm with password"}
        </Button>
      </form>
      <p className="text-sm text-secondary">Or use a one-time code:</p>
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={!contacts.has_verified_email || ask.pending}
          onClick={() => void sendCode("EMAIL")}
        >
          Code to {contacts.masked_email ?? "verified email"}
        </Button>
        <Button
          disabled={!contacts.has_verified_mobile || ask.pending}
          onClick={() => void sendCode("SMS")}
        >
          Code to {contacts.masked_mobile ?? "verified mobile"}
        </Button>
      </div>
      {!contacts.has_verified_email && !contacts.has_verified_mobile && (
        <p className="text-sm text-secondary">
          No verified email or mobile is on your account, so only the password is available.
        </p>
      )}
      <ActionError failure={ask.failure} />
    </div>
  );
}
