"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, FormField, Input, Notice, PasswordField, linkClass } from "@/design-system";
import { forgotPassword, resetPassword } from "@/lib/api/auth";

import { useBotCheck } from "./bot-check";
import { AuthPage, PASSWORD_HINT, passwordProblems } from "./ui";

export function ForgotPassword() {
  const [identifier, setIdentifier] = useState("");
  const [error, setError] = useState<string>();
  const [sent, setSent] = useState<string | null>(null);
  const { pending, failure, run } = useAction();
  // SEC-BOT-001: recovery initiation sends a message, so each request needs a check.
  const bot = useBotCheck("password_recovery");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!identifier.trim()) return setError("Enter your username, email address or mobile number.");
    if (!bot.ready) return;
    setError(undefined);
    const token = bot.take();
    const result = await run(() => forgotPassword(identifier.trim(), token));
    if (result?.ok) setSent(result.data.message);
  }

  return (
    <AuthPage
      title="Forgot your password?"
      description="Enter your username, verified email address or verified mobile number."
      footer={
        <Link className={linkClass} href="/login">
          Back to sign in
        </Link>
      }
    >
      {sent ? (
        <Notice tone="success">
          {sent} The message is sent only if the details match an account. The link works once
          and expires in 30 minutes.
        </Notice>
      ) : (
        <form onSubmit={submit} noValidate className="space-y-4">
          <FormField label="Username, email or mobile number" error={error}>
            {(props) => (
              <Input
                {...props}
                autoComplete="username"
                autoCapitalize="none"
                value={identifier}
                onChange={(event) => setIdentifier(event.target.value)}
              />
            )}
          </FormField>
          {bot.widget}
          <ActionError failure={failure} />
          <Button
            type="submit"
            variant="primary"
            className="w-full"
            disabled={pending || !bot.ready}
          >
            {pending ? "Sending…" : "Send reset instructions"}
          </Button>
        </form>
      )}
    </AuthPage>
  );
}

/**
 * The recovery link carries a one-time secret in its address. It is moved into memory
 * and removed from the address bar and history straight away.
 */
let captured: string | null | undefined;

/** Reads the token from the address once, then removes it from the address and history. */
function takeToken(): string | null {
  if (captured === undefined) {
    captured = new URLSearchParams(window.location.search).get("token") || null;
  }
  return captured;
}

const noSubscription = () => () => {};

export function ResetPassword() {
  // False while the server renders and during hydration, so both agree.
  const mounted = useSyncExternalStore(noSubscription, () => true, () => false);
  const [token, setToken] = useState<string | null | undefined>(() =>
    typeof window === "undefined" ? undefined : takeToken(),
  );
  // Scrub the token from the address bar after render (never during render).
  useEffect(() => {
    if (window.location.search.includes("token=")) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirmation?: string }>({});
  const [done, setDone] = useState(false);
  const { pending, failure, run } = useAction();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems = passwordProblems(password, confirmation);
    setErrors(problems);
    if (problems.password || problems.confirmation || !token) return;
    const result = await run(() =>
      resetPassword({
        token,
        new_password: password,
        new_password_confirmation: confirmation,
      }),
    );
    if (result?.ok) {
      setPassword("");
      setConfirmation("");
      setToken(null);
      setDone(true);
    }
  }

  return (
    <AuthPage
      title="Choose a new password"
      footer={
        <Link className={linkClass} href="/login">
          Back to sign in
        </Link>
      }
    >
      {done ? (
        <Notice tone="success">
          Your password was changed and you were signed out everywhere. Sign in with the new password.
        </Notice>
      ) : !mounted || token === undefined ? null : token === null ? (
        <div className="space-y-3">
          <Notice tone="warning">
            This page needs the link from your reset message. Open that link again, or ask for a
            new one.
          </Notice>
          <Link className={linkClass} href="/forgot-password">
            Ask for a new link
          </Link>
        </div>
      ) : (
        <form onSubmit={submit} noValidate className="space-y-4">
          <PasswordField
            label="New password"
            autoComplete="new-password"
            value={password}
            onChange={setPassword}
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
          <ActionError failure={failure} />
          {failure?.code === "INVALID_RECOVERY_TOKEN" && (
            <Link className={linkClass} href="/forgot-password">
              Ask for a new link
            </Link>
          )}
          <Button type="submit" variant="primary" className="w-full" disabled={pending}>
            {pending ? "Saving…" : "Change password"}
          </Button>
        </form>
      )}
    </AuthPage>
  );
}
