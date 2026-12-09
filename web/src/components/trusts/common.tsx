"use client";

import { useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, FormField, Input, Notice } from "@/design-system";
import { appointFirstSuperAdmin, type SuperAdmin } from "@/lib/api/organizations";
import { emailError } from "@/lib/format";

export function TimezoneField({
  value,
  onChange,
  error,
}: {
  value: string;
  onChange: (value: string) => void;
  error?: string;
}) {
  return (
    <FormField label="Time zone" error={error} hint="For schools in India, use Asia/Kolkata.">
      {(props) => (
        <>
          <Input
            {...props}
            list="time-zones"
            maxLength={64}
            value={value}
            onChange={(event) => onChange(event.target.value)}
          />
          <datalist id="time-zones">
            {["Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Europe/London", "UTC"].map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
        </>
      )}
    </FormField>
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
  onDone?: (admin: SuperAdmin) => void;
}) {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string>();
  const [appointed, setAppointed] = useState<SuperAdmin | null>(null);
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
        {appointed.login_email} is now the first Super Administrator. They can use this access once
        they can sign in with this email address; no email has been sent.
      </Notice>
    );
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-3">
      <FormField
        label="First Super Administrator’s email"
        error={error}
        hint="Usually a trustee. This can be done only once for a Trust."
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
