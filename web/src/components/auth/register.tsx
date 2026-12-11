"use client";

import Link from "next/link";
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
  checkUsername,
  completeRegistration,
  registerWithUsername,
  requestRegistrationOtp,
  startContactRegistration,
  type OtpRequested,
  type RegistrationIntent,
} from "@/lib/api/auth";
import {
  classifyIdentifier,
  identifierError,
  identifierHint,
  usernameError,
  type IdentifierKind,
} from "@/lib/identifier";

import { useBotCheck } from "./bot-check";
import { AuthPage, OtpStep, PASSWORD_HINT, passwordProblems } from "./ui";

const CHANNEL = { email: "EMAIL", mobile: "SMS" } as const;

export function Register() {
  const [done, setDone] = useState(false);

  if (done) {
    return (
      <AuthPage title="Account created">
        <div className="space-y-4">
          <Notice tone="success">
            Your account is ready. It does not give access to any school or Trust yet: an
            administrator must invite you or add you to one.
          </Notice>
          <Link href="/login" className="inline-block font-medium text-link hover:underline">
            Go to sign in
          </Link>
        </div>
      </AuthPage>
    );
  }

  return (
    <AuthPage
      title="Create an account"
      description="Enter your name and a username, email address or mobile number."
      footer={
        <>
          Already registered?{" "}
          <Link className={linkClass} href="/login">
            Sign in
          </Link>
        </>
      }
    >
      <UnifiedRegistration onDone={() => setDone(true)} />
    </AuthPage>
  );
}

type Names = { first_name: string; last_name: string };

const nameProblems = (v: Names) => ({
  first_name: v.first_name.trim() ? undefined : "Enter your first name.",
  last_name: v.last_name.trim() ? undefined : "Enter your last name.",
});

/**
 * One registration form. The identifier's format decides the method, using the existing
 * endpoints unchanged:
 * - username → availability check, then password and confirmation (/auth/register/username);
 * - email or mobile → one registration intent, a code, then verify (no password).
 * Registration never grants any organisation, Trust or school access.
 */
function UnifiedRegistration({ onDone }: { onDone: () => void }) {
  const [names, setNames] = useState<Names>({ first_name: "", last_name: "" });
  const [identifier, setIdentifier] = useState("");
  const [asUsername, setAsUsername] = useState(false);
  // The username that passed the availability check; password fields show only then.
  const [username, setUsername] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [errors, setErrors] = useState<Record<string, string | undefined>>({});
  // A contact registration: its channel, the intent (created once) and the code request.
  const [contact, setContact] = useState<{ kind: "email" | "mobile"; target: string } | null>(null);
  const [intent, setIntent] = useState<RegistrationIntent | null>(null);
  const [otp, setOtp] = useState<OtpRequested | null>(null);
  const { pending, failure, run, clear } = useAction();
  // SEC-BOT-001: account creation and every code delivery need a fresh check.
  const bot = useBotCheck("register");

  const detected = classifyIdentifier(identifier);
  const ambiguous = "ambiguous" in detected && detected.ambiguous;
  const kind: IdentifierKind | "empty" | "unknown" =
    ambiguous && asUsername ? "username" : detected.kind;
  const locked = username !== null || intent !== null;
  // The username availability check sends nothing and creates nothing, so it needs no token.
  const needsBotCheck = username !== null || intent !== null || kind === "email" || kind === "mobile";

  function change() {
    setUsername(null);
    setPassword("");
    setConfirmation("");
    setContact(null);
    setIntent(null);
    setOtp(null);
    setErrors({});
    clear();
  }

  // The intent is created once; sending the code can be retried without making another.
  async function sendCode(channel: "EMAIL" | "SMS", intentToken: string) {
    const botToken = bot.take();
    const code = await run(() => requestRegistrationOtp(channel, intentToken, botToken));
    if (code?.ok) setOtp(code.data);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const named = nameProblems(names);

    if (username !== null) {
      const found = passwordProblems(password, confirmation);
      const problems = { ...named, password: found.password, confirmation: found.confirmation };
      setErrors(problems);
      if (Object.values(problems).some(Boolean) || !bot.ready) return;
      const botToken = bot.take();
      const result = await run(() =>
        registerWithUsername(
          { ...names, username, password, password_confirmation: confirmation },
          botToken,
        ),
      );
      if (result?.ok) {
        setPassword("");
        setConfirmation("");
        onDone();
      }
      return;
    }

    if (intent && contact) {
      if (!bot.ready) return;
      return void (await sendCode(CHANNEL[contact.kind], intent.intent_token));
    }

    const problem =
      kind === "username" ? usernameError(identifier) : identifierError(identifier, kind);
    const problems = { ...named, identifier: problem };
    setErrors(problems);
    if (Object.values(problems).some(Boolean) || kind === "empty" || kind === "unknown") return;
    const value = identifier.trim();

    if (kind === "username") {
      const checked = await run(() => checkUsername(value));
      if (!checked?.ok) return;
      if (!checked.data.available) {
        setErrors({ identifier: checked.data.reason ?? "This username is not available." });
        return;
      }
      setUsername(checked.data.username || value);
      return;
    }

    const channel = CHANNEL[kind];
    if (!bot.ready) return;
    const started = await run(() => startContactRegistration(channel, { ...names, target: value }));
    if (!started?.ok) return;
    setContact({ kind, target: value });
    setIntent(started.data);
    await sendCode(channel, started.data.intent_token);
  }

  if (intent && otp && contact) {
    const held = intent;
    const channel = CHANNEL[contact.kind];
    return (
      <OtpStep
        requested={otp}
        destinationLabel={contact.target}
        promise="sent"
        verifyLabel="Verify and create account"
        onVerify={async (code) => {
          const result = await completeRegistration(channel, held.intent_token, code);
          if (result.ok) onDone();
          return result;
        }}
        onResend={(token) => requestRegistrationOtp(channel, held.intent_token, token)}
        botAction="register"
        onBack={change}
      />
    );
  }

  const label =
    username !== null
      ? pending
        ? "Creating account…"
        : "Create account"
      : intent
        ? pending
          ? "Sending code…"
          : "Send the code again"
        : kind === "email" || kind === "mobile"
          ? pending
            ? "Sending code…"
            : "Send verification code"
          : pending
            ? "Checking…"
            : "Continue";

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="First name" error={errors.first_name}>
          {(props) => (
            <Input
              {...props}
              autoComplete="given-name"
              maxLength={80}
              value={names.first_name}
              onChange={(event) => setNames((n) => ({ ...n, first_name: event.target.value }))}
            />
          )}
        </FormField>
        <FormField label="Last name" error={errors.last_name}>
          {(props) => (
            <Input
              {...props}
              autoComplete="family-name"
              maxLength={80}
              value={names.last_name}
              onChange={(event) => setNames((n) => ({ ...n, last_name: event.target.value }))}
            />
          )}
        </FormField>
      </div>
      <FormField
        label="Username, email or mobile number"
        error={errors.identifier}
        hint={locked ? undefined : identifierHint(kind, "register")}
      >
        {(props) =>
          locked ? (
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
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              maxLength={254}
              value={identifier}
              onChange={(event) => {
                setIdentifier(event.target.value);
                setAsUsername(false);
                setErrors((e) => ({ ...e, identifier: undefined }));
              }}
            />
          )
        }
      </FormField>
      {!locked && ambiguous && (
        <p className="text-sm text-secondary">
          {asUsername ? "This will be your username." : "Want this as a username instead of a mobile number?"}{" "}
          <LinkButton onClick={() => setAsUsername((c) => !c)}>
            {asUsername ? "Use it as a mobile number" : "Use it as a username"}
          </LinkButton>
        </p>
      )}
      {username !== null && (
        <>
          <Notice tone="success">This username is available.</Notice>
          <PasswordField
            label="Password"
            autoComplete="new-password"
            value={password}
            onChange={setPassword}
            error={errors.password}
            hint={PASSWORD_HINT}
            autoFocus
          />
          <PasswordField
            label="Confirm password"
            autoComplete="new-password"
            value={confirmation}
            onChange={setConfirmation}
            error={errors.confirmation}
          />
        </>
      )}
      {needsBotCheck && bot.widget}
      <ActionError failure={failure} />
      <Button
        type="submit"
        variant="primary"
        className="w-full"
        disabled={pending || (needsBotCheck && !bot.ready)}
      >
        {label}
      </Button>
    </form>
  );
}
