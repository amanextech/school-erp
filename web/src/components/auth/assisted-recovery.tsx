"use client";

/**
 * AUTH-034: recovery with the institution's help, on the person's own device. The server
 * keeps the device's credential in an HttpOnly cookie (it must survive the visit to the
 * institution, up to 24 hours): no script, administrator or address ever carries it. It is
 * cleared when used or discarded, expires by itself, and is useless once a case is cancelled.
 */

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  DetailList,
  FormField,
  Input,
  LoadingState,
  Notice,
  PasswordField,
  linkClass,
} from "@/design-system";
import {
  completeAssistedRecovery,
  currentAssistedRecovery,
  discardAssistedRecovery,
  requestAssistedRecovery,
  type AssistedRecoveryRequest,
} from "@/lib/api/auth";
import { useCapabilities } from "@/lib/capabilities";
import { formatDateTime } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { useBotCheck } from "./bot-check";
import { AuthPage, PASSWORD_HINT, passwordProblems } from "./ui";

export function AssistedRecovery() {
  const capabilities = useCapabilities();

  return (
    <AuthPage
      title="Recover with your institution’s help"
      description="For an account with no verified email address."
      footer={
        <Link className={linkClass} href="/">
          Back to sign in
        </Link>
      }
    >
      {capabilities.loading ? (
        <LoadingState label="Checking availability" />
      ) : !capabilities.assisted ? (
        <Notice>
          Assisted recovery is not available. Contact your institution’s administrator.
        </Notice>
      ) : (
        <Held />
      )}
    </AuthPage>
  );
}

function Held() {
  const { resource, retry } = useResource(currentAssistedRecovery, "assisted-recovery-current");
  return (
    <ResourceView resource={resource} onRetry={retry}>
      {(held) => (
        <Journey
          initial={
            held.case_number && held.expires_at
              ? { case_number: held.case_number, expires_at: held.expires_at }
              : null
          }
        />
      )}
    </ResourceView>
  );
}

function Journey({ initial }: { initial: AssistedRecoveryRequest | null }) {
  const [request, setRequest] = useState(initial);
  const [done, setDone] = useState(false);

  if (done) {
    return <Notice tone="success">Your new password is set. Sign in with it.</Notice>;
  }
  if (!request) return <Start onStarted={setRequest} />;
  return (
    <Finish request={request} onDone={() => setDone(true)} onDiscard={() => setRequest(null)} />
  );
}

function Start({ onStarted }: { onStarted: (value: AssistedRecoveryRequest) => void }) {
  const [identifier, setIdentifier] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();
  const bot = useBotCheck("password_recovery");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!identifier.trim()) return setError("Enter your username, mobile number or email address.");
    if (!bot.ready) return;
    setError(undefined);
    const token = bot.take();
    const result = await run(() => requestAssistedRecovery(identifier.trim(), token));
    if (result?.ok) onStarted(result.data);
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <p className="text-sm text-secondary">
        Use your own device and keep using this browser until you finish. Do not use a shared
        computer.
      </p>
      <FormField label="Username, mobile number or email address" error={error}>
        {(props) => (
          <Input
            {...props}
            autoCapitalize="none"
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
          />
        )}
      </FormField>
      {bot.widget}
      <ActionError failure={failure} />
      <Button type="submit" variant="primary" className="w-full" disabled={pending || !bot.ready}>
        {pending ? "Starting…" : "Start a recovery request"}
      </Button>
    </form>
  );
}

function Finish({
  request,
  onDone,
  onDiscard,
}: {
  request: AssistedRecoveryRequest;
  onDone: () => void;
  onDiscard: () => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirmation?: string }>({});
  const { pending, failure, run } = useAction();
  const discard = useAction();

  async function withdraw() {
    const result = await discard.run(discardAssistedRecovery);
    if (result?.ok) onDiscard();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems = passwordProblems(password, confirmation);
    setErrors(problems);
    if (problems.password || problems.confirmation) return;
    const result = await run(() =>
      completeAssistedRecovery({
        case_number: request.case_number,
        new_password: password,
        new_password_confirmation: confirmation,
        ...(username.trim() ? { username: username.trim() } : {}),
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <div className="space-y-4">
      <DetailList
        items={[
          ["Case number", <strong key="n">{request.case_number}</strong>],
          ["Valid until", formatDateTime(request.expires_at)],
        ]}
      />
      <ol className="list-decimal space-y-1 pl-5 text-sm">
        <li>Visit your institution with photo identity and give them only the case number.</li>
        <li>Two different authorised people must check and approve it.</li>
        <li>Return here on this device and set a password within 30 minutes of approval.</li>
      </ol>
      <p className="text-sm text-secondary">
        Nobody needs your password or anything else from this screen.
      </p>
      <form onSubmit={submit} noValidate className="space-y-3">
        <FormField
          label="Username (only if your account has none)"
          hint="Needed when you have no username and no verified mobile number."
        >
          {(props) => (
            <Input
              {...props}
              autoCapitalize="none"
              maxLength={32}
              value={username}
              onChange={(event) => setUsername(event.target.value)}
            />
          )}
        </FormField>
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
        <Button type="submit" variant="primary" className="w-full" disabled={pending}>
          {pending ? "Saving…" : "Set new password"}
        </Button>
      </form>
      <ActionError failure={discard.failure} />
      <Button disabled={discard.pending} onClick={() => void withdraw()}>
        Discard this request
      </Button>
    </div>
  );
}
