"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { findLegalDocumentByCode } from "@/components/legal/legal-catalog";
import {
  Button,
  Checkbox,
  FieldGroup,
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
  getRegistrationRequirements,
  type LegalAcceptanceIn,
} from "@/lib/api/legal";
import {
  classifyIdentifier,
  identifierError,
  identifierHint,
  usernameError,
  type IdentifierKind,
} from "@/lib/identifier";
import { useCapabilities } from "@/lib/capabilities";
import { useResource } from "@/lib/use-resource";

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
          <Link href="/" className="inline-block font-medium text-link hover:underline">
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
          <Link className={linkClass} href="/">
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
  const capabilities = useCapabilities();
  const legalReq = useResource(() => getRegistrationRequirements(), "registration-legal-req");
  const [legalChecked, setLegalChecked] = useState<Record<number, boolean>>({});
  const [staleNotice, setStaleNotice] = useState(false);

  const detected = classifyIdentifier(identifier);
  const ambiguous = "ambiguous" in detected && detected.ambiguous;
  const kind: IdentifierKind | "empty" | "unknown" =
    ambiguous && asUsername ? "username" : detected.kind;
  // An email or mobile registration needs a code, so the channel has to be offered.
  const unavailable =
    (kind === "email" || kind === "mobile") && !capabilities.loading && !capabilities[kind];
  const locked = username !== null || intent !== null;
  // The username availability check sends nothing and creates nothing, so it needs no token.
  const needsBotCheck = username !== null || intent !== null || kind === "email" || kind === "mobile";

  const reqData = legalReq.resource.state === "ready" ? legalReq.resource.data : null;
  const activeRequirements = (reqData?.requirements ?? []).filter((r) => r.version !== null);
  const collectionNotice = activeRequirements.find(
    (r) => r.document_code === "DATA_COLLECTION_NOTICE",
  );
  const legalBlocked = Boolean(reqData?.enforced && !reqData.publication_complete);

  function selectedAcceptances(): LegalAcceptanceIn[] | undefined {
    if (!reqData) return undefined;
    const chosen = activeRequirements
      .filter((r) => r.version && legalChecked[r.version.id])
      .map((r) => ({ document_version_id: r.version!.id, action: r.action }));
    return chosen.length > 0 ? chosen : undefined;
  }

  function legalProblems(): string | undefined {
    if (!reqData?.enforced) return undefined;
    if (!reqData.publication_complete) {
      return "Registration is temporarily unavailable while required legal documents are pending publication.";
    }
    const missing = activeRequirements.some((r) => r.version && !legalChecked[r.version.id]);
    return missing
      ? "Please acknowledge the Privacy Policy and Personal Data Collection Notice and accept the Terms of Service."
      : undefined;
  }

  async function handleLegalStaleIfNeeded(code?: string) {
    if (code === "LEGAL_VERSION_OUTDATED" || code === "LEGAL_VERSION_INVALID") {
      setLegalChecked({});
      setStaleNotice(true);
      await legalReq.reload();
    }
  }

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
      const legalErr = legalProblems();
      const problems = {
        ...named,
        password: found.password,
        confirmation: found.confirmation,
        legal: legalErr,
      };
      setErrors(problems);
      if (Object.values(problems).some(Boolean) || !bot.ready || legalBlocked) return;
      setStaleNotice(false);
      const botToken = bot.take();
      const legal_acceptances = selectedAcceptances();
      const result = await run(() =>
        registerWithUsername(
          {
            ...names,
            username,
            password,
            password_confirmation: confirmation,
            ...(legal_acceptances ? { legal_acceptances } : {}),
          },
          botToken,
        ),
      );
      if (result?.ok) {
        setPassword("");
        setConfirmation("");
        onDone();
      } else if (result && !result.ok) {
        await handleLegalStaleIfNeeded(result.code);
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

    if (!capabilities[kind]) return;
    const channel = CHANNEL[kind];
    const legalErr = legalProblems();
    if (legalErr) {
      setErrors((e) => ({ ...e, legal: legalErr }));
      return;
    }
    if (!bot.ready || legalBlocked) return;
    setStaleNotice(false);
    const legal_acceptances = selectedAcceptances();
    const started = await run(() =>
      startContactRegistration(channel, {
        ...names,
        target: value,
        ...(legal_acceptances ? { legal_acceptances } : {}),
      }),
    );
    if (!started?.ok) {
      if (started && !started.ok) await handleLegalStaleIfNeeded(started.code);
      return;
    }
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
      {unavailable && (
        <Notice tone="warning">
          Registration by {kind === "email" ? "email address" : "mobile number"} is not available
          right now. Use {kind === "mobile" && capabilities.email ? "an email address or " : ""}a
          username.
          {capabilities.failed && (
            <>
              {" "}
              <LinkButton onClick={capabilities.retry}>Check again</LinkButton>
            </>
          )}
        </Notice>
      )}
      {collectionNotice?.version && (
        <Notice tone="info">
          <p className="text-sm">
            Before entering your details, please review our{" "}
            <Link
              href={`${findLegalDocumentByCode("DATA_COLLECTION_NOTICE")?.href ?? "/legal/data-collection-notice"}?context=register`}
              target="_blank"
              rel="noopener noreferrer"
              className={linkClass}
            >
              {collectionNotice.version.title}
            </Link>
            . Optional processing preferences can be managed in your account after signing in.
          </p>
        </Notice>
      )}
      {legalBlocked && (
        <Notice tone="error">
          Registration is temporarily unavailable while required legal documents are pending
          publication.
        </Notice>
      )}
      {staleNotice && (
        <Notice tone="warning">
          A legal document was updated. Please review the refreshed documents below and confirm
          again before submitting.
        </Notice>
      )}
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
      {activeRequirements.length > 0 && (username !== null || kind === "email" || kind === "mobile") && (
        <FieldGroup legend={reqData?.enforced ? "Required legal confirmations" : "Legal notices & terms"}>
          <div className="space-y-1">
            {activeRequirements.map((req) => {
              const version = req.version!;
              const meta = findLegalDocumentByCode(req.document_code);
              const title = version.title || meta?.title || req.document_code;
              const verb =
                req.action === "ACCEPTED"
                  ? "I accept the"
                  : "I acknowledge that I have been shown the";
              return (
                <Checkbox
                  key={version.id}
                  checked={!!legalChecked[version.id]}
                  onChange={(e) => {
                    setLegalChecked((prev) => ({ ...prev, [version.id]: e.target.checked }));
                    setErrors((prev) => ({ ...prev, legal: undefined }));
                  }}
                >
                  {verb}{" "}
                  {meta ? (
                    <Link
                      href={meta.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className={linkClass}
                    >
                      {title}
                    </Link>
                  ) : (
                    title
                  )}{" "}
                  ({version.version_label})
                </Checkbox>
              );
            })}
          </div>
          {errors.legal && (
            <p role="alert" className="mt-1 text-xs text-danger-text">
              {errors.legal}
            </p>
          )}
        </FieldGroup>
      )}
      {needsBotCheck && bot.widget}
      <ActionError failure={failure} />
      <Button
        type="submit"
        variant="primary"
        className="w-full"
        disabled={pending || legalBlocked || (needsBotCheck && !bot.ready)}
      >
        {label}
      </Button>
    </form>
  );
}
