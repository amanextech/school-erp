"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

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
import {
  getMe,
  homeFor,
  loginWithPassword,
  logout,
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
import { ENTRY, SIGNED_OUT_PARAM, mayUseEntry, type SignInContext } from "@/lib/entry";
import { useCapabilities } from "@/lib/capabilities";
import { useSession } from "@/lib/session";

import { useBotCheck } from "./bot-check";
import { AuthPage, OtpStep } from "./ui";

export { mobileError } from "@/lib/identifier";

const CHANNEL = { email: "EMAIL", mobile: "SMS" } as const;

const COPY: Record<SignInContext, { title: string; description: string }> = {
  institutional: {
    title: "Institutional Sign In",
    description: "Sign in with your username, verified email address or mobile number and your password.",
  },
  platform: {
    title: "Platform Administration Sign In",
    description: "Sign in with your username, verified email address or mobile number and your password.",
  },
};

/**
 * One sign-in form, rendered at exactly two entry points (AUTH-ROUTING-001-R2): the
 * institutional entry "/" and the Platform Administration entry "/platform". Both use the
 * same API, session cookie, CSRF and Turnstile protection; only the heading and the
 * entry-point eligibility check differ.
 *
 * The person types a username, email address or mobile number; the format alone decides how
 * it is read (the person can override an all-digit value to be a username). Password sign-in
 * is the primary path for all three (/auth/login/password with an explicit identifier_type);
 * a verified email or mobile can instead receive a one-time code
 * (/auth/login/{email,mobile}/otp and /verify).
 */
export function Login({ context = "institutional" }: { context?: SignInContext }) {
  const params = useSearchParams();
  const requested = params.get("next");
  // An unsafe destination is ignored: the person goes to their own home instead.
  const next = (requested && safeNext(requested, "")) || null;
  const router = useRouter();
  const pathname = usePathname();
  const { retry, status } = useSession();
  const [denied, setDenied] = useState(false);
  // Arrived here from the sign-out action (AUTH-ROUTING-001-R2: sign-out returns to the
  // entry point); only a confirmation, it changes nothing. GROUP-B-LEGAL-AND-UX-001: it is
  // remembered, then the one-time marker is taken out of the address (keeping any `next`),
  // so a refresh, a bookmark or a later visit never shows an old confirmation again.
  // The marker can also arrive after the form is on screen (another request noticed the
  // ended session first and brought the person here), so it is noticed whenever it appears.
  const marked = params.get(SIGNED_OUT_PARAM) === "1";
  const [signedOut, setSignedOut] = useState(marked);
  if (marked && !signedOut) setSignedOut(true);
  useEffect(() => {
    if (!params.has(SIGNED_OUT_PARAM)) return;
    const rest = new URLSearchParams(params.toString());
    rest.delete(SIGNED_OUT_PARAM);
    const query = rest.toString();
    // The browser's own history API, which Next.js keeps in step with useSearchParams: unlike
    // a router navigation it does not re-render the route, so the confirmation stays shown.
    window.history.replaceState(window.history.state, "", query ? `${pathname}?${query}` : pathname);
  }, [params, pathname]);

  async function signedIn() {
    const me = await getMe();
    // Eligibility is checked only after the server accepted the credentials. An account
    // that belongs to the other entry point is signed straight out again, so this entry
    // never leaves it a session.
    if (me.ok && !mayUseEntry(context, me.data)) {
      await logout();
      setDenied(true);
      return;
    }
    // Re-read who is signed in, then go where the person was heading, or to their home.
    retry();
    router.replace(next ?? (me.ok ? homeFor(me.data) : ENTRY[context]));
  }

  const other = context === "platform" ? ENTRY.institutional : ENTRY.platform;
  const otherHref = next ? `${other}?next=${encodeURIComponent(next)}` : other;

  return (
    <AuthPage
      title={COPY[context].title}
      description={COPY[context].description}
      // GROUP-A-UI-FIX-001: no public registration from the Platform Administration entry;
      // operators are provisioned, never self-registered. Institutional registration stays.
      footer={
        context === "institutional" ? (
          <>
            New here?{" "}
            <Link className={linkClass} href="/register">
              Create an account
            </Link>
          </>
        ) : undefined
      }
    >
      <div className="space-y-4" data-sign-in-context={context}>
        {denied && (
          <Notice tone="error">
            {context === "platform" ? (
              <>
                This account does not have Platform Administration access, so you have not been
                signed in here. Trustees, principals and school staff sign in at the{" "}
                <Link className={linkClass} href={otherHref}>
                  institutional sign-in page
                </Link>
                .
              </>
            ) : (
              <>
                This account signs in through Platform Administration, so you have not been signed
                in here.{" "}
                <Link className={linkClass} href={otherHref}>
                  Go to Platform Administration sign-in
                </Link>
                .
              </>
            )}
          </Notice>
        )}
        {status.state === "signed_out" && signedOut && !denied && (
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
        <UnifiedLogin
          onSignedIn={() => void signedIn()}
          onEdit={() => setDenied(false)}
        />
      </div>
    </AuthPage>
  );
}

function UnifiedLogin({ onSignedIn, onEdit }: { onSignedIn: () => void; onEdit: () => void }) {
  const [identifier, setIdentifier] = useState("");
  // Set when an all-digit value should be read as a username rather than a mobile number.
  const [asUsername, setAsUsername] = useState(false);
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ identifier?: string; password?: string }>({});
  // The verified contact a one-time code was sent to (the alternative to a password).
  const [requested, setRequested] = useState<{ kind: "email" | "mobile"; sent: OtpRequested } | null>(null);
  const { pending, failure, run, clear } = useAction();
  // SEC-BOT-001: one check for the whole sign-in journey, shown with the form
  // (GROUP-A-UI-FIX-001: single-step sign-in, the check sits before the Sign in button).
  const bot = useBotCheck("login");
  const capabilities = useCapabilities();

  const detected = classifyIdentifier(identifier);
  const ambiguous = "ambiguous" in detected && detected.ambiguous;
  const kind: IdentifierKind | "empty" | "unknown" =
    ambiguous && asUsername ? "username" : detected.kind;
  const value = identifier.trim();
  const codeKind = kind === "email" || kind === "mobile" ? kind : null;

  /** The identifier as typed, if it can be used; otherwise shows why not. */
  function checkedKind(): IdentifierKind | null {
    const problem = identifierError(identifier, kind);
    if (problem || kind === "empty" || kind === "unknown") {
      setErrors({ identifier: problem });
      return null;
    }
    return kind;
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const confirmed = checkedKind();
    if (!confirmed) return;
    if (!password) return setErrors({ password: "Enter your password." });
    if (!bot.ready) return;
    setErrors({});
    const token = bot.take();
    const result = await run(() => loginWithPassword(confirmed, value, password, token));
    if (result?.ok) {
      setPassword("");
      onSignedIn();
    }
  }

  async function sendCode() {
    const confirmed = checkedKind();
    if (confirmed !== "email" && confirmed !== "mobile") return;
    if (!bot.ready) return;
    setPassword("");
    setErrors({});
    const token = bot.take();
    const result = await run(() => requestLoginOtp(CHANNEL[confirmed], value, token));
    if (result?.ok) setRequested({ kind: confirmed, sent: result.data });
  }

  if (requested) {
    const channel = CHANNEL[requested.kind];
    return (
      <OtpStep
        requested={requested.sent}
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
          onEdit();
          clear();
        }}
      />
    );
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <FormField
        label="Username, email or mobile number"
        error={errors.identifier}
        hint={identifierHint(kind, "sign-in")}
      >
        {(props) => (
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
              onEdit();
              clear();
            }}
          />
        )}
      </FormField>
      {ambiguous && (
        <p className="text-sm text-secondary">
          {asUsername ? "Signing in with this as your username." : "Is this your username, not a mobile number?"}{" "}
          <LinkButton onClick={() => setAsUsername((current) => !current)}>
            {asUsername ? "Use it as a mobile number" : "Use it as a username"}
          </LinkButton>
        </p>
      )}
      <PasswordField
        label="Password"
        value={password}
        onChange={(next) => {
          setPassword(next);
          if (errors.password) setErrors({});
        }}
        error={errors.password}
        autoComplete="current-password"
      />
      {bot.widget}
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
      <Button type="submit" variant="primary" className="w-full" disabled={pending || !bot.ready}>
        {pending ? "Signing in…" : "Sign in"}
      </Button>
      {codeKind && !capabilities.loading && !capabilities[codeKind] && (
        <p className="text-center text-sm text-secondary">
          {codeKind === "email" ? "Email" : "Text message"} sign-in codes are not available. Use
          your password.
        </p>
      )}
      {codeKind && capabilities[codeKind] && (
        <p className="text-center text-sm">
          <LinkButton onClick={() => void sendCode()} disabled={pending || !bot.ready}>
            {codeKind === "email" ? "Email me a sign-in code instead" : "Text me a sign-in code instead"}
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
