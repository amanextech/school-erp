"use client";

import { useRef, useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { PASSWORD_HINT, passwordProblems } from "@/components/auth/ui";
import { Button, Card, Notice, PasswordField } from "@/design-system";
import { changePassword } from "@/lib/api/auth";

import { ReauthPanel } from "./reauth";

/**
 * Changing the password keeps this session and signs out the others. A stale
 * confirmation of identity is not an error to the person: it opens the confirmation
 * step, and the change is sent again once it succeeds.
 */
export function PasswordChange() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [errors, setErrors] = useState<{ current?: string; password?: string; confirmation?: string }>({});
  const [changed, setChanged] = useState(false);
  const [needsProof, setNeedsProof] = useState(false);
  const { pending, failure, run } = useAction();
  const lastTry = useRef<(() => Promise<void>) | null>(null);

  async function send() {
    const result = await run(() =>
      changePassword({
        current_password: current,
        new_password: next,
        new_password_confirmation: confirmation,
      }),
    );
    if (result?.ok) {
      setCurrent("");
      setNext("");
      setConfirmation("");
      setNeedsProof(false);
      setChanged(true);
    } else if (result && result.code === "REAUTHENTICATION_REQUIRED") {
      lastTry.current = send;
      setNeedsProof(true);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setChanged(false);
    const found = passwordProblems(next, confirmation);
    const problems = { current: current ? undefined : "Enter your current password.", ...found };
    setErrors(problems);
    if (problems.current || found.password || found.confirmation) return;
    await send();
  }

  return (
    <div className="space-y-4">
      <Card title="Change password">
        <form onSubmit={submit} noValidate className="space-y-4">
          <PasswordField label="Current password" value={current} onChange={setCurrent} error={errors.current} />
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
          {failure?.code !== "REAUTHENTICATION_REQUIRED" && <ActionError failure={failure} />}
          {changed && (
            <Notice tone="success">
              Your password was changed. You stay signed in here; your other sessions were signed out.
            </Notice>
          )}
          <Button type="submit" variant="primary" disabled={pending}>
            {pending ? "Saving…" : "Change password"}
          </Button>
        </form>
      </Card>
      {needsProof && (
        <ReauthPanel
          onDone={() => {
            setNeedsProof(false);
            void lastTry.current?.();
          }}
        />
      )}
    </div>
  );
}
