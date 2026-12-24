"use client";

/**
 * AUTH-033: an invited member of staff creates their account, from the emailed link or
 * with a code sent to the invited email address or mobile number. The request for a code
 * is answered the same way whether or not an invitation exists. Activating does not sign
 * in and grants nothing: the invitation is accepted afterwards.
 */

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { findLegalDocumentByCode } from "@/components/legal/legal-catalog";
import {
  Button,
  Checkbox,
  FieldGroup,
  FormField,
  Input,
  LinkButton,
  Notice,
  PasswordField,
  linkClass,
} from "@/design-system";
import { completeActivation, startActivation, type ActivationContact } from "@/lib/api/auth";
import { getRegistrationRequirements } from "@/lib/api/legal";
import { useCapabilities } from "@/lib/capabilities";
import { classifyIdentifier } from "@/lib/identifier";
import { readLinkToken, scrubLinkToken } from "@/lib/link-token";
import { useResource } from "@/lib/use-resource";

import { useBotCheck } from "./bot-check";
import { AuthPage, PASSWORD_HINT, passwordProblems } from "./ui";

const noSubscription = () => () => {};

type Proof = { token: string } | (ActivationContact & { message: string });

export function Activate() {
  const mounted = useSyncExternalStore(noSubscription, () => true, () => false);
  const [proof, setProof] = useState<Proof | null>(() => {
    const token = typeof window === "undefined" ? null : readLinkToken();
    return token ? { token } : null;
  });
  const [done, setDone] = useState(false);
  useEffect(() => {
    scrubLinkToken();
  }, []);

  return (
    <AuthPage
      title="Activate your account"
      description="For staff who have been invited to a school or Trust."
      footer={
        <Link className={linkClass} href="/">
          Already have an account? Sign in
        </Link>
      }
    >
      {done ? (
        <div className="space-y-4">
          <Notice tone="success">
            Your account is active. Sign in, then accept your invitation. You have no access to an
            institution until you accept.
          </Notice>
          <Link className={linkClass} href="/">
            Go to sign in
          </Link>
        </div>
      ) : !mounted ? null : proof === null ? (
        <RequestCode onRequested={setProof} />
      ) : (
        <Complete proof={proof} onDone={() => setDone(true)} onRestart={() => setProof(null)} />
      )}
    </AuthPage>
  );
}

function RequestCode({ onRequested }: { onRequested: (proof: Proof) => void }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();
  const bot = useBotCheck("register");
  const capabilities = useCapabilities();
  const what = capabilities.mobile
    ? capabilities.email
      ? "email address or mobile number"
      : "mobile number"
    : "email address";

  async function submit(event: FormEvent) {
    event.preventDefault();
    const text = value.trim();
    const kind = classifyIdentifier(text).kind;
    if (kind !== "email" && kind !== "mobile") {
      return setError(`Enter the ${what} you were invited with.`);
    }
    if (!capabilities[kind]) {
      return setError(
        `Activation codes by ${kind === "email" ? "email" : "text message"} are not available.`,
      );
    }
    if (!bot.ready) return;
    setError(undefined);
    const contact: ActivationContact = kind === "email" ? { email: text } : { mobile_number: text };
    const token = bot.take();
    const result = await run(() => startActivation(contact, token));
    if (result?.ok) onRequested({ ...contact, message: result.data.message });
  }

  if (!capabilities.loading && !capabilities.email && !capabilities.mobile) {
    return (
      <div className="space-y-3">
        <Notice tone="warning">
          Activation codes are not available right now. If you received an activation link, open
          it, or ask your institution.
        </Notice>
        {capabilities.failed && <Button onClick={capabilities.retry}>Check again</Button>}
      </div>
    );
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <p className="text-sm text-secondary">
        If you received an activation link, open it. Otherwise ask for instructions here.
      </p>
      <FormField label={`Invited ${what}`} error={error}>
        {(props) => (
          <Input
            {...props}
            autoCapitalize="none"
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        )}
      </FormField>
      {bot.widget}
      <ActionError failure={failure} />
      <Button type="submit" variant="primary" className="w-full" disabled={pending || !bot.ready || capabilities.loading}>
        {pending ? "Sending…" : "Send activation instructions"}
      </Button>
    </form>
  );
}

function Complete({
  proof,
  onDone,
  onRestart,
}: {
  proof: Proof;
  onDone: () => void;
  onRestart: () => void;
}) {
  const byCode = !("token" in proof);
  const [code, setCode] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [errors, setErrors] = useState<Record<string, string | undefined>>({});
  const [checked, setChecked] = useState<Record<number, boolean>>({});
  const legal = useResource(getRegistrationRequirements, "activation-legal");
  const { pending, failure, run } = useAction();

  const data = legal.resource.state === "ready" ? legal.resource.data : null;
  const required = (data?.requirements ?? []).filter((item) => item.version !== null);
  const blocked = Boolean(data?.enforced && !data.publication_complete);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems = {
      code: byCode && !/^\d{6}$/.test(code) ? "Enter the 6-digit code." : undefined,
      first: first.trim() ? undefined : "Enter your first name.",
      last: last.trim() ? undefined : "Enter your last name.",
      legal:
        data?.enforced && required.some((item) => !checked[item.version!.id])
          ? "Please confirm each legal notice to continue."
          : undefined,
      ...passwordProblems(password, confirmation),
    };
    setErrors(problems);
    if (Object.values(problems).some(Boolean) || blocked) return;
    const accepted = required
      .filter((item) => checked[item.version!.id])
      .map((item) => ({ document_version_id: item.version!.id, action: item.action }));
    const who =
      "token" in proof
        ? { token: proof.token }
        : "email" in proof
          ? { email: proof.email, otp_code: code }
          : { mobile_number: proof.mobile_number, otp_code: code };
    const result = await run(() =>
      completeActivation({
        ...who,
        first_name: first.trim(),
        last_name: last.trim(),
        password,
        password_confirmation: confirmation,
        ...(accepted.length ? { legal_acceptances: accepted } : {}),
      }),
    );
    if (result?.ok) {
      setPassword("");
      setConfirmation("");
      onDone();
    } else if (result?.code?.startsWith("LEGAL_VERSION")) {
      setChecked({});
      await legal.reload();
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      {byCode && (
        <>
          <Notice>{(proof as { message: string }).message}</Notice>
          <FormField label="6-digit code" error={errors.code}>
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
        </>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="First name" error={errors.first}>
          {(props) => (
            <Input {...props} autoComplete="given-name" maxLength={100} value={first} onChange={(e) => setFirst(e.target.value)} />
          )}
        </FormField>
        <FormField label="Last name" error={errors.last}>
          {(props) => (
            <Input {...props} autoComplete="family-name" maxLength={100} value={last} onChange={(e) => setLast(e.target.value)} />
          )}
        </FormField>
      </div>
      <PasswordField
        label="Password"
        autoComplete="new-password"
        value={password}
        onChange={setPassword}
        error={errors.password}
        hint={PASSWORD_HINT}
      />
      <PasswordField
        label="Confirm password"
        autoComplete="new-password"
        value={confirmation}
        onChange={setConfirmation}
        error={errors.confirmation}
      />
      {blocked && (
        <Notice tone="error">
          Activation is temporarily unavailable while required legal documents are pending
          publication.
        </Notice>
      )}
      {required.length > 0 && (
        <FieldGroup legend="Legal confirmations">
          <div className="space-y-1">
            {required.map((item) => {
              const version = item.version!;
              const meta = findLegalDocumentByCode(item.document_code);
              const title = version.title || meta?.title || item.document_code;
              return (
                <Checkbox
                  key={version.id}
                  checked={!!checked[version.id]}
                  onChange={(event) =>
                    setChecked((now) => ({ ...now, [version.id]: event.target.checked }))
                  }
                >
                  {item.action === "ACCEPTED" ? "I accept the" : "I acknowledge that I have been shown the"}{" "}
                  {meta ? (
                    <Link href={meta.href} target="_blank" rel="noopener noreferrer" className={linkClass}>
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
      <ActionError failure={failure} />
      <Button type="submit" variant="primary" className="w-full" disabled={pending || blocked}>
        {pending ? "Activating…" : "Activate account"}
      </Button>
      <p className="text-center text-sm">
        <LinkButton onClick={onRestart}>Ask for new instructions</LinkButton>
      </p>
    </form>
  );
}
