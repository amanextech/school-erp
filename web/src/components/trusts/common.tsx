"use client";

import { useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, FormField, Input, Notice } from "@/design-system";
import { appointFirstSuperAdmin, type Invitation } from "@/lib/api/organizations";
import { emailError, INSTITUTION_TIME_ZONE, INSTITUTION_TIME_ZONE_LABEL } from "@/lib/format";

/**
 * The institutional time zone as plain information; there is nothing to choose. When the server reports a zone
 * other than Asia/Kolkata (an older record) it is shown as is, never relabelled as IST.
 */
export function TimezoneNote({ zone, bare }: { zone?: string | null; bare?: boolean }) {
  const label = !zone || zone === INSTITUTION_TIME_ZONE ? INSTITUTION_TIME_ZONE_LABEL : zone;
  if (bare) return <span data-testid="timezone-value">{label}</span>;
  return (
    <p className="text-sm text-secondary" data-testid="timezone-note">
      Time zone: <span className="font-medium text-primary">{label}</span>
    </p>
  );
}

export const FIRST_ADMIN_FORBIDDEN =
  "Only a platform owner can appoint a Trust’s first Super Administrator.";

export function FirstAdminForm({
  organizationId,
  onDone,
}: {
  /** `null` while no valid Trust has been chosen. */
  organizationId: number | null;
  onDone?: (invitation: Invitation) => void;
}) {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string>();
  const [appointed, setAppointed] = useState<Invitation | null>(null);
  const { pending, failure, run } = useAction();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = emailError(email);
    setError(problem);
    if (problem || organizationId === null) return;
    const result = await run(() => appointFirstSuperAdmin(organizationId, email.trim()));
    if (result?.ok) {
      setAppointed(result.data);
      onDone?.(result.data);
    }
  }

  if (appointed) {
    return (
      <Notice tone="success">
        An invitation to be the first Super Administrator was recorded for{" "}
        {appointed.invited_email}. They get access only after signing in as the account that has
        verified this email address and accepting it. Appointing again replaces it until then. No
        email has been sent.
      </Notice>
    );
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-3">
      <FormField
        label="First Super Administrator’s email"
        error={error}
        hint="Usually a trustee. Once someone has accepted, this cannot be done again."
      >
        {(props) => (
          <Input
            {...props}
            type="email"
            autoComplete="off"
            maxLength={254}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        )}
      </FormField>
      <ActionError failure={failure} forbidden={FIRST_ADMIN_FORBIDDEN} />
      <Button type="submit" variant="primary" disabled={pending || organizationId === null}>
        {pending ? "Appointing…" : "Appoint Super Administrator"}
      </Button>
    </form>
  );
}
