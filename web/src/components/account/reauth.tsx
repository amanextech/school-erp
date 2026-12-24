"use client";

/**
 * Confirming it is you again, for sensitive operations. The server accepts one proof and
 * says which kinds this session may use (reauthentication_methods); only those are offered.
 * The destination is never typed here. Proof is valid for 15 minutes.
 */

import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { OtpStep } from "@/components/auth/ui";
import { Button, Notice, PasswordField } from "@/design-system";
import {
  getContacts,
  reauthenticate,
  requestReauthOtp,
  type ContactStatus,
  type ReauthMethod,
  type OtpRequested,
} from "@/lib/api/auth";
import { useCapabilities } from "@/lib/capabilities";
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

export function ReauthOptions({ onDone, stronger }: { onDone: () => void; stronger?: boolean }) {
  const { resource, retry } = useResource(getContacts, "reauth-contacts");
  return (
    <ResourceView resource={resource} onRetry={retry} label="Loading confirmation options">
      {(contacts) => <Options contacts={contacts} stronger={stronger} onDone={onDone} />}
    </ResourceView>
  );
}

/** What the server listed, or, from an older answer, what the account holds. */
function methodsOf(contacts: ContactStatus): ReauthMethod[] {
  if (contacts.reauthentication_methods) return contacts.reauthentication_methods;
  return [
    "PASSWORD",
    ...(contacts.has_verified_email ? (["EMAIL_OTP"] as const) : []),
    ...(contacts.has_verified_mobile ? (["SMS_OTP"] as const) : []),
  ];
}

function Options({
  contacts,
  stronger,
  onDone,
}: {
  contacts: ContactStatus;
  stronger?: boolean;
  onDone: () => void;
}) {
  const capabilities = useCapabilities();
  const methods = methodsOf(contacts).filter(
    (method) =>
      (method !== "EMAIL_OTP" || capabilities.email) &&
      (method !== "SMS_OTP" || (capabilities.mobile && !stronger)),
  );
  const [channel, setChannel] = useState<"EMAIL" | "SMS" | null>(null);
  const [requested, setRequested] = useState<OtpRequested | null>(null);
  const [password, setPassword] = useState("");
  const [missing, setMissing] = useState(false);
  const proof = useAction();
  const ask = useAction();

  async function withPassword(event: FormEvent) {
    event.preventDefault();
    if (!password) return setMissing(true);
    setMissing(false);
    const result = await proof.run(() => reauthenticate({ password }));
    if (result?.ok) {
      setPassword("");
      onDone();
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
          if (result.ok) onDone();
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

  const byEmail = methods.includes("EMAIL_OTP");
  const bySms = methods.includes("SMS_OTP");
  return (
    <div className="space-y-4">
      {methods.includes("PASSWORD") && (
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
      )}
      {(byEmail || bySms) && (
        <>
          <p className="text-sm text-secondary">
            {methods.includes("PASSWORD") ? "Or use a one-time code:" : "Use a one-time code:"}
          </p>
          <div className="flex flex-wrap gap-2">
            {byEmail && (
              <Button disabled={ask.pending} onClick={() => void sendCode("EMAIL")}>
                Code to {contacts.masked_email ?? "verified email"}
              </Button>
            )}
            {bySms && (
              <Button disabled={ask.pending} onClick={() => void sendCode("SMS")}>
                Code to {contacts.masked_mobile ?? "verified mobile"}
              </Button>
            )}
          </div>
        </>
      )}
      {methods.length === 0 && (
        <Notice tone="warning">
          This account has no way to confirm identity right now. Contact your administrator.
        </Notice>
      )}
      <ActionError failure={ask.failure} />
    </div>
  );
}
