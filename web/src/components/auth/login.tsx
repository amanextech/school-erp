"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import {
  Button,
  FormField,
  Input,
  InputAction,
  InputWithAction,
  LinkButton,
  Notice,
  PasswordField,
  linkClass,
} from "@/design-system";
import {
  getMe,
  homeFor,
  loginWithPassword,
  requestLoginOtp,
  safeNext,
  verifyLoginOtp,
  type OtpRequested,
} from "@/lib/api/auth";
import {
  classifyIdentifier,
  identifierError,
  identifierHint,
  type IdentifierKind,
} from "@/lib/identifier";
import { useSession } from "@/lib/session";

import { useBotCheck } from "./bot-check";
import { AuthPage, OtpStep } from "./ui";

export { mobileError } from "@/lib/identifier";

const CHANNEL = { email: "EMAIL", mobile: "SMS" } as const;

/**
 * One sign-in form. The person types a username, email address or mobile number; the
 * format alone decides how it is read (the person can override an all-digit value to be a
 * username). Password sign-in is the primary path for all three (/auth/login/password with
 * an explicit identifier_type); a verified email or mobile can instead receive a one-time
 * code (/auth/login/{email,mobile}/otp and /verify).
 */
export function Login() {
  const params = useSearchParams();
  const requested = params.get("next");
  const next = requested ? safeNext(requested) : null;
  const router = useRouter();
  const { retry, status } = useSession();

  async function signedIn() {
    // Re-read who is signed in, then go where the person was heading, or to their home.
    retry();
    if (next) return router.replace(next);
    const me = await getMe();
    router.replace(me.ok ? homeFor(me.data) : "/trusts");
  }

  return (
    <AuthPage
      title="Sign in"
      description="Enter your username, email address or mobile number to continue."
      footer={
        <>
          New here?{" "}
          <Link className={linkClass} href="/register">
            Create an account
          </Link>
        </>
      }
    >
      <div className="space-y-4">
        {status.state === "signed_out" && status.byUser && (
          <Notice tone="success">You have signed out.</Notice>
        )}
        {status.state === "ready" && (
          <Notice>
            You are already signed in.{" "}
            <Link className={linkClass} href={next ?? homeFor(status.me)}>
              Continue
            </Link>
          </Notice>
        )}
        <UnifiedLogin onSignedIn={() => void signedIn()} />
      </div>
    </AuthPage>
  );
}

function UnifiedLogin({ onSignedIn }: { onSignedIn: () => void }) {
  const [identifier, setIdentifier] = useState("");
  // Set when an all-digit value should be read as a username rather than a mobile number.
  const [asUsername, setAsUsername] = useState(false);
  // The kind confirmed with Continue; until then only the identifier box is shown.
  const [confirmed, setConfirmed] = useState<IdentifierKind | null>(null);
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ identifier?: string; password?: string }>({});
  const [requested, setRequested] = useState<OtpRequested | null>(null);
  const { pending, failure, run, clear } = useAction();
  // SEC-BOT-001: one check for the sign-in journey, shown only once the identifier is
  // confirmed (never while simply browsing to the page).
  const bot = useBotCheck("login");

  const detected = classifyIdentifier(identifier);
  const ambiguous = "ambiguous" in detected && detected.ambiguous;
  const kind: IdentifierKind | "empty" | "unknown" =
    ambiguous && asUsername ? "username" : detected.kind;
  const value = identifier.trim();

  function change() {
    setConfirmed(null);
    setPassword("");
    setErrors({});
    clear();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (confirmed) {
      if (!password) return setErrors({ password: "Enter your password." });
      if (!bot.ready) return;
      setErrors({});
      const token = bot.take();
      const result = await run(() => loginWithPassword(confirmed, value, password, token));
      if (result?.ok) {
        setPassword("");
        onSignedIn();
      }
      return;
    }
    const problem = identifierError(identifier, kind);
    setErrors({ identifier: problem });
    if (problem || kind === "empty" || kind === "unknown") return;
    setConfirmed(kind);
  }

  async function sendCode() {
    if (confirmed !== "email" && confirmed !== "mobile") return;
    if (!bot.ready) return;
    setPassword("");
    setErrors({});
    const token = bot.take();
    const result = await run(() => requestLoginOtp(CHANNEL[confirmed], value, token));
    if (result?.ok) setRequested(result.data);
  }

  if (requested && (confirmed === "email" || confirmed === "mobile")) {
    const channel = CHANNEL[confirmed];
    return (
      <OtpStep
        requested={requested}
        destinationLabel={value}
        verifyLabel="Sign in"
        onVerify={async (code) => {
          const result = await verifyLoginOtp(channel, value, code);
          if (result.ok) onSignedIn();
          return result;
        }}
        onResend={(token) => requestLoginOtp(channel, value, token)}
        botAction="login"
        onBack={() => {
          setRequested(null);
          change();
        }}
      />
    );
  }

  const onPassword = confirmed !== null;

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <FormField
        label="Username, email or mobile number"
        error={errors.identifier}
        hint={onPassword ? undefined : identifierHint(kind, "sign-in")}
      >
        {(props) =>
          onPassword ? (
            <InputWithAction
              {...props}
              name="username"
              autoComplete="username"
              readOnly
              value={identifier}
              reserve="5.5rem"
              action={
                <InputAction onClick={change} aria-label="Change username, email or mobile number">
                  Change
                </InputAction>
              }
            />
          ) : (
            <Input
              {...props}
              name="username"
              type="text"
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              value={identifier}
              onChange={(event) => {
                setIdentifier(event.target.value);
                setAsUsername(false);
                setErrors({});
              }}
            />
          )
        }
      </FormField>
      {!onPassword && ambiguous && (
        <p className="text-sm text-secondary">
          {asUsername ? "Signing in with this as your username." : "Is this your username, not a mobile number?"}{" "}
          <LinkButton onClick={() => setAsUsername((current) => !current)}>
            {asUsername ? "Use it as a mobile number" : "Use it as a username"}
          </LinkButton>
        </p>
      )}
      {onPassword && (
        <PasswordField
          label="Password"
          value={password}
          onChange={setPassword}
          error={errors.password}
          autoFocus
        />
      )}
      {onPassword && bot.widget}
      <ActionError failure={failure} />
      {failure?.code === "INVALID_CREDENTIALS" && (
        <p className="text-sm text-secondary">
          If you cannot sign in, your account may be unavailable. Email and mobile sign-in work
          only once that contact is verified. Contact your administrator, or{" "}
          <Link className={linkClass} href="/forgot-password">
            reset your password
          </Link>
          .
        </p>
      )}
      <Button
        type="submit"
        variant="primary"
        className="w-full"
        disabled={pending || (onPassword && !bot.ready)}
      >
        {onPassword ? (pending ? "Signing in…" : "Sign in") : "Continue"}
      </Button>
      {(confirmed === "email" || confirmed === "mobile") && (
        <p className="text-center text-sm">
          <LinkButton onClick={() => void sendCode()} disabled={pending || !bot.ready}>
            {confirmed === "email" ? "Email me a sign-in code instead" : "Text me a sign-in code instead"}
          </LinkButton>
        </p>
      )}
      <p className="text-center text-sm">
        <Link className={linkClass} href="/forgot-password">
          Forgot your password?
        </Link>
      </p>
    </form>
  );
}
