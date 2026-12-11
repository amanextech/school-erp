"use client";

/** Pieces shared by every public sign-in, registration and recovery screen. */

import { useEffect, useState, type ReactNode } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { BrandLogo, Button, Card, FormField, Input, Notice, PageHeader } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import type { OtpRequested } from "@/lib/api/auth";
import { messageForCode } from "@/lib/api/messages";
import { parseInstant } from "@/lib/format";
import type { TurnstileAction } from "@/lib/turnstile";

import { useBotCheck } from "./bot-check";

/** A narrow, centred page for one task. */
export function AuthPage({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-md space-y-5 py-2 sm:py-6">
      {/* The artwork has its own margin, so the negative margin keeps the form close. */}
      <div className="-mb-4 -mt-3 flex justify-center">
        <BrandLogo priority className="w-36 sm:w-44" />
      </div>
      <PageHeader accent title={title} description={description} />
      <Card>{children}</Card>
      {footer && <p className="text-center text-sm text-secondary">{footer}</p>}
    </div>
  );
}

export const PASSWORD_HINT = "At least 12 characters. Do not use your name, username or a common password.";

/** Whole seconds until a moment the server named; 0 once it has passed. */
export function useCountdown(until: string | undefined) {
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (!until) return;
    const tick = () =>
      setLeft(Math.max(0, Math.ceil((parseInstant(until).getTime() - Date.now()) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [until]);
  return left;
}

/** Checks the new password and its confirmation the way the server will, before sending. */
export function passwordProblems(password: string, confirmation: string) {
  const problems: { password?: string; confirmation?: string } = {};
  if (password.length < 12) problems.password = "Use at least 12 characters.";
  else if (password.length > 128) problems.password = "Use no more than 128 characters.";
  if (confirmation !== password) problems.confirmation = "The two passwords do not match.";
  return problems;
}

/**
 * The code step. It says what the server confirmed, which is that a request was
 * accepted, never that a message arrived. For sign-in the server answers the same
 * way whether or not the account exists, so this wording must not promise delivery.
 */
export function OtpStep({
  requested,
  destinationLabel,
  verifyLabel,
  onVerify,
  onResend,
  onBack,
  promise = "requested",
  botAction,
}: {
  requested: OtpRequested;
  destinationLabel: string;
  verifyLabel: string;
  onVerify: (code: string) => Promise<ApiResult<unknown>>;
  /** Receives a fresh bot-check token when `botAction` is set (public journeys only). */
  onResend: (botToken: string | null) => Promise<ApiResult<OtpRequested>>;
  onBack: () => void;
  /** "sent" only where the server states the code was sent (registration, contacts). */
  promise?: "requested" | "sent";
  /** Public sign-in and registration: each resend is a new delivery and needs a new check. */
  botAction?: TurnstileAction;
}) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string>();
  const [current, setCurrent] = useState(requested);
  const [resent, setResent] = useState(false);
  const verify = useAction();
  const resend = useAction();
  const bot = useBotCheck(botAction ?? "login");
  const botOn = botAction !== undefined && bot.enabled;
  const wait = useCountdown(current.resend_available_at);
  const expired = useCountdown(current.expires_at) === 0;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code.trim())) return setError("Enter the 6-digit code.");
    setError(undefined);
    await verify.run(async () => {
      const result = await onVerify(code.trim());
      // The server answers a wrong sign-in code with its generic credentials error.
      // Here the person only entered a code, so say that, not "username or password".
      if (!result.ok && result.code === "INVALID_CREDENTIALS") {
        return { ...result, code: "INVALID_OTP", message: messageForCode("INVALID_OTP") ?? result.message };
      }
      return result;
    });
  }

  async function again() {
    if (botOn && !bot.ready) return;
    const token = botOn ? bot.take() : null;
    const result = await resend.run(() => onResend(token));
    if (result?.ok) {
      setCurrent(result.data);
      setCode("");
      setResent(true);
    }
  }

  const shown =
    current.masked_mobile ??
    current.masked_email ??
    current.masked_destination ??
    current.masked_target ??
    destinationLabel;

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <Notice>
        {promise === "sent"
          ? `A 6-digit code was sent to ${shown}.`
          : `We have asked for a 6-digit code to be sent to ${shown}. It can take a minute; if it does not arrive, you can ask again.`}{" "}
        {resent && "A new code was requested; earlier codes no longer work."}
      </Notice>
      <FormField label="6-digit code" error={error} hint="The code works once and expires in 5 minutes.">
        {(props) => (
          <Input
            {...props}
            inputMode="numeric"
            autoComplete="one-time-code"
            autoFocus
            maxLength={6}
            value={code}
            onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
          />
        )}
      </FormField>
      {expired && (
        <Notice tone="warning">This code has expired. Ask for a new one to continue.</Notice>
      )}
      <ActionError failure={verify.failure} />
      <ActionError failure={resend.failure} />
      {botOn && wait === 0 && bot.widget}
      <Button type="submit" variant="primary" className="w-full" disabled={verify.pending || expired}>
        {verify.pending ? "Checking…" : verifyLabel}
      </Button>
      <div className="grid grid-cols-2 gap-2">
        <Button
          className="whitespace-nowrap"
          disabled={wait > 0 || resend.pending || (botOn && !bot.ready)}
          onClick={() => void again()}
        >
          {resend.pending ? "Sending…" : wait > 0 ? `Resend in ${wait}s` : "Resend code"}
        </Button>
        <Button className="whitespace-nowrap" onClick={onBack}>
          Start again
        </Button>
      </div>
    </form>
  );
}
