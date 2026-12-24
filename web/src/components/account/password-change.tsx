"use client";

import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { PASSWORD_HINT, passwordProblems, useCountdown } from "@/components/auth/ui";
import { Button, Card, FormField, Input, LinkButton, Notice, PasswordField } from "@/design-system";
import {
  changePassword,
  getContacts,
  requestPasswordChangeOtp,
  type OtpRequested,
  type PasswordChangeMethod,
} from "@/lib/api/auth";
import { useCapabilities } from "@/lib/capabilities";
import { useResource } from "@/lib/use-resource";

/**
 * Changing the password keeps this session and signs out the others. The proof is one the
 * server lists for this account (password_change_methods): the current password, or a code
 * sent to the verified email. A recent confirmation of identity is asked for by the shared
 * prompt when the server requires it.
 */
export function PasswordChange() {
  const { resource, retry } = useResource(getContacts, "password-change-methods");
  const capabilities = useCapabilities();
  if (capabilities.loading) return null;
  return (
    <ResourceView resource={resource} onRetry={retry} label="Loading password options">
      {(contacts) => (
        <ChangeForm
          methods={(contacts.password_change_methods ?? ["CURRENT_PASSWORD"]).filter(
            (method) => method !== "EMAIL_OTP" || capabilities.email,
          )}
          email={contacts.masked_email ?? "your verified email"}
        />
      )}
    </ResourceView>
  );
}

function ChangeForm({ methods, email }: { methods: PasswordChangeMethod[]; email: string }) {
  const [method, setMethod] = useState<PasswordChangeMethod>(methods[0] ?? "CURRENT_PASSWORD");
  const [current, setCurrent] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState<OtpRequested | null>(null);
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [errors, setErrors] = useState<{ proof?: string; password?: string; confirmation?: string }>({});
  const [changed, setChanged] = useState(false);
  const change = useAction();
  const send = useAction();
  const wait = useCountdown(sent?.resend_available_at);

  if (methods.length === 0) {
    return (
      <Card title="Change password">
        <Notice>
          This account cannot change its password here. Add and verify an email address, or use{" "}
          password recovery.
        </Notice>
      </Card>
    );
  }

  const byCode = method === "EMAIL_OTP";

  async function sendCode() {
    const result = await send.run(() => requestPasswordChangeOtp("EMAIL"));
    if (result?.ok) {
      setSent(result.data);
      setCode("");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setChanged(false);
    const found = passwordProblems(next, confirmation);
    const proof = byCode
      ? /^\d{6}$/.test(code.trim())
        ? undefined
        : "Enter the 6-digit code."
      : current
        ? undefined
        : "Enter your current password.";
    setErrors({ proof, ...found });
    if (proof || found.password || found.confirmation) return;
    const result = await change.run(() =>
      changePassword({
        ...(byCode ? { otp_channel: "EMAIL" as const, otp_code: code.trim() } : { current_password: current }),
        new_password: next,
        new_password_confirmation: confirmation,
      }),
    );
    if (result?.ok) {
      setCurrent("");
      setCode("");
      setSent(null);
      setNext("");
      setConfirmation("");
      setChanged(true);
    }
  }

  return (
    <Card title="Change password">
      <form onSubmit={submit} noValidate className="space-y-4">
        {byCode ? (
          <div className="space-y-3">
            {sent && (
              <Notice>
                A code was requested for {sent.masked_destination ?? email}. It can take a minute to
                arrive.
              </Notice>
            )}
            <Button disabled={send.pending || wait > 0} onClick={() => void sendCode()}>
              {wait > 0 ? `Send again in ${wait}s` : sent ? "Send another code" : `Send a code to ${email}`}
            </Button>
            <ActionError failure={send.failure} />
            <FormField label="6-digit code" error={errors.proof}>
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
          </div>
        ) : (
          <PasswordField label="Current password" value={current} onChange={setCurrent} error={errors.proof} />
        )}
        {methods.length > 1 && (
          <p className="text-sm">
            <LinkButton onClick={() => setMethod(byCode ? "CURRENT_PASSWORD" : "EMAIL_OTP")}>
              {byCode ? "Use my current password instead" : "Use an email code instead"}
            </LinkButton>
          </p>
        )}
        <PasswordField
          label="New password"
          autoComplete="new-password"
          value={next}
          onChange={setNext}
          error={errors.password}
          hint={PASSWORD_HINT}
        />
        <PasswordField
          label="Confirm new password"
          autoComplete="new-password"
          value={confirmation}
          onChange={setConfirmation}
          error={errors.confirmation}
        />
        <ActionError failure={change.failure} />
        {changed && (
          <Notice tone="success">
            Your password was changed. You stay signed in here; your other sessions were signed out.
          </Notice>
        )}
        <Button type="submit" variant="primary" disabled={change.pending}>
          {change.pending ? "Saving…" : "Change password"}
        </Button>
      </form>
    </Card>
  );
}
