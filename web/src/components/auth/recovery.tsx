"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";

import { ActionError, useAction } from "@/components/api-states";
import {
  Button,
  FormField,
  Input,
  LinkButton,
  Notice,
  PasswordField,
  linkClass,
} from "@/design-system";
import { forgotPassword, resetPassword, verifyRecoveryCode } from "@/lib/api/auth";
import { useCapabilities } from "@/lib/capabilities";
import { readLinkToken, scrubLinkToken } from "@/lib/link-token";

import { useBotCheck } from "./bot-check";
import { AuthPage, PASSWORD_HINT, passwordProblems } from "./ui";

const NO_MESSAGE =
  "If nothing arrives, try another method or ask your institution. Recovery messages go by email only.";

const backToSignIn = (
  <Link className={linkClass} href="/">
    Back to sign in
  </Link>
);

export function ForgotPassword() {
  const [identifier, setIdentifier] = useState("");
  const [method, setMethod] = useState<"LINK" | "CODE">("LINK");
  const [error, setError] = useState<string>();
  const [sent, setSent] = useState<string | null>(null);
  const [code, setCode] = useState("");
  // Held in memory only, between the accepted code and the new password.
  const [token, setToken] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const request = useAction();
  const verify = useAction();
  // SEC-BOT-001: recovery initiation sends a message, so each request needs a check.
  const bot = useBotCheck("password_recovery");
  const capabilities = useCapabilities();

  async function ask() {
    if (!bot.ready) return;
    const botToken = bot.take();
    const result = await request.run(() => forgotPassword(identifier.trim(), botToken, method));
    if (result?.ok) {
      setSent(result.data.message);
      setCode("");
      verify.clear();
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!identifier.trim()) return setError("Enter your username, email address or mobile number.");
    setError(undefined);
    await ask();
  }

  async function submitCode(event: FormEvent) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code)) return setError("Enter the 6-digit code.");
    setError(undefined);
    const result = await verify.run(() => verifyRecoveryCode(identifier.trim(), code));
    if (result?.ok) setToken(result.data.reset_token);
  }

  function startAgain() {
    setSent(null);
    setError(undefined);
    request.clear();
  }

  if (done) {
    return (
      <AuthPage title="Choose a new password" footer={backToSignIn}>
        <PasswordChanged />
      </AuthPage>
    );
  }

  if (token) {
    return (
      <AuthPage title="Choose a new password" footer={backToSignIn}>
        <NewPasswordForm
          token={token}
          onDone={() => {
            setToken(null);
            setDone(true);
          }}
          expired={
            <LinkButton
              onClick={() => {
                setToken(null);
                startAgain();
              }}
            >
              Ask for a new code
            </LinkButton>
          }
        />
      </AuthPage>
    );
  }

  return (
    <AuthPage
      title="Forgot your password?"
      description="Enter your username, verified email address or verified mobile number."
      footer={backToSignIn}
    >
      {sent && method === "LINK" && (
        <Notice tone="success">
          {sent} The message is sent only if the details match an account. The link works once
          and expires in 30 minutes. {NO_MESSAGE}
        </Notice>
      )}
      {sent && method === "CODE" && (
        <form onSubmit={submitCode} noValidate className="space-y-4">
          <Notice>
            {sent} A code is sent only if the details match an account. It works once and expires
            in 10 minutes. {NO_MESSAGE}
          </Notice>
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
          <ActionError failure={verify.failure} />
          <ActionError failure={request.failure} />
          {bot.widget}
          <Button type="submit" variant="primary" className="w-full" disabled={verify.pending}>
            {verify.pending ? "Checking…" : "Continue"}
          </Button>
          <div className="grid grid-cols-2 gap-2">
            <Button disabled={request.pending || !bot.ready} onClick={() => void ask()}>
              Send a new code
            </Button>
            <Button onClick={startAgain}>Start again</Button>
          </div>
        </form>
      )}
      {!sent && !capabilities.loading && !capabilities.email && (
        <div className="space-y-3">
          <Notice tone="warning">
            Password recovery by email is not available right now. Contact your administrator.
          </Notice>
          {capabilities.failed && <Button onClick={capabilities.retry}>Check again</Button>}
          {capabilities.assisted && (
            <p className="text-center text-sm">
              <Link className={linkClass} href="/account-recovery">
                Recover with your institution’s help
              </Link>
            </p>
          )}
        </div>
      )}
      {!sent && (capabilities.loading || capabilities.email) && (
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
          <ActionError failure={request.failure} />
          <Button
            type="submit"
            variant="primary"
            className="w-full"
            disabled={request.pending || !bot.ready || !capabilities.email}
          >
            {request.pending
              ? "Sending…"
              : method === "CODE"
                ? "Email me a code"
                : "Send reset instructions"}
          </Button>
          <p className="text-center text-sm">
            <LinkButton onClick={() => setMethod(method === "CODE" ? "LINK" : "CODE")}>
              {method === "CODE" ? "Email me a link instead" : "Use a code instead of a link"}
            </LinkButton>
          </p>
          {capabilities.assisted && (
            <p className="text-center text-sm">
              <Link className={linkClass} href="/account-recovery">
                No verified email? Recover with your institution’s help
              </Link>
            </p>
          )}
        </form>
      )}
    </AuthPage>
  );
}

function PasswordChanged() {
  return (
    <Notice tone="success">
      Your password was changed and you were signed out everywhere. Sign in with the new password.
    </Notice>
  );
}

function NewPasswordForm({
  token,
  onDone,
  expired,
}: {
  token: string;
  onDone: () => void;
  /** Offered when the server says the credential is no longer usable. */
  expired: ReactNode;
}) {
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirmation?: string }>({});
  const { pending, failure, run } = useAction();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems = passwordProblems(password, confirmation);
    setErrors(problems);
    if (problems.password || problems.confirmation) return;
    const result = await run(() =>
      resetPassword({ token, new_password: password, new_password_confirmation: confirmation }),
    );
    if (result?.ok) {
      setPassword("");
      setConfirmation("");
      onDone();
    }
  }

  return (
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
      {failure?.code === "INVALID_RECOVERY_TOKEN" && expired}
      <Button type="submit" variant="primary" className="w-full" disabled={pending}>
        {pending ? "Saving…" : "Change password"}
      </Button>
    </form>
  );
}

let captured: string | null | undefined;

/** Reads the token from the address once; it is scrubbed after the first render. */
function takeToken(): string | null {
  if (captured === undefined) captured = readLinkToken();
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
    scrubLinkToken();
  }, []);
  const [done, setDone] = useState(false);

  return (
    <AuthPage title="Choose a new password" footer={backToSignIn}>
      {done ? (
        <PasswordChanged />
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
        <NewPasswordForm
          token={token}
          onDone={() => {
            captured = undefined;
            setToken(null);
            setDone(true);
          }}
          expired={
            <Link className={linkClass} href="/forgot-password">
              Ask for a new link
            </Link>
          }
        />
      )}
    </AuthPage>
  );
}
