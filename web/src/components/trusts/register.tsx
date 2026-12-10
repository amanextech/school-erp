"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, Card, FormField, Input, Notice, PageHeader, buttonClass } from "@/design-system";
import { registerOrganization, type Organization } from "@/lib/api/organizations";

import { FirstAdminForm, TimezoneField } from "./common";

const EMPTY = { legal_name: "", display_name: "", timezone: "Asia/Kolkata" };

const newKey = () =>
  globalThis.crypto?.randomUUID?.() ?? `trust-${Date.now()}-${Math.random().toString(36).slice(2)}`;

export function RegisterTrust() {
  const [values, setValues] = useState(EMPTY);
  const [errors, setErrors] = useState<Partial<typeof EMPTY>>({});
  const [created, setCreated] = useState<Organization | null>(null);
  const { pending, failure, run, clear } = useAction();
  // Retrying the same details reuses the key, so the server cannot register twice.
  const attempt = useRef<{ key: string; details: string } | null>(null);

  const set = (name: keyof typeof EMPTY) => (value: string) =>
    setValues((current) => ({ ...current, [name]: value }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = {
      legal_name: values.legal_name.trim(),
      display_name: values.display_name.trim(),
      timezone: values.timezone.trim(),
    };
    const problems: Partial<typeof EMPTY> = {};
    if (!body.legal_name) problems.legal_name = "Enter the legal name.";
    if (!body.display_name) problems.display_name = "Enter the display name.";
    if (!body.timezone) problems.timezone = "Choose a time zone.";
    setErrors(problems);
    if (Object.keys(problems).length) return;

    const details = JSON.stringify(body);
    if (attempt.current?.details !== details) attempt.current = { key: newKey(), details };
    const key = attempt.current.key;
    const result = await run(() => registerOrganization(body, key));
    if (result?.ok) setCreated(result.data);
  }

  if (created) {
    return (
      <div className="mx-auto max-w-2xl space-y-4">
        <PageHeader title="Trust registered" />
        <Notice tone="success">
          <strong>{created.display_name}</strong> was registered. Note these for platform
          administration: Trust ID <strong>{created.id}</strong>, record version{" "}
          <strong>{created.row_version}</strong>.
        </Notice>
        <Card title="Next: appoint the first Super Administrator">
          <FirstAdminForm organizationId={created.id} />
        </Card>
        <div className="flex flex-wrap gap-2">
          <Button
            onClick={() => {
              setCreated(null);
              setValues(EMPTY);
              attempt.current = null;
              clear();
            }}
          >
            Register another Trust
          </Button>
          <Link href="/trusts" className={buttonClass()}>
            Back to Trusts
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <PageHeader
        title="Register a Trust"
        description="For a trust, society or school group. A standalone school is onboarded separately. Only a platform owner can do either."
      />
      <Card>
        <form onSubmit={submit} noValidate className="space-y-4">
          <FormField label="Legal name" error={errors.legal_name} hint="As on the registration papers.">
            {(props) => (
              <Input
                {...props}
                maxLength={240}
                value={values.legal_name}
                onChange={(event) => set("legal_name")(event.target.value)}
              />
            )}
          </FormField>
          <FormField label="Display name" error={errors.display_name} hint="Shown on screens.">
            {(props) => (
              <Input
                {...props}
                maxLength={160}
                value={values.display_name}
                onChange={(event) => set("display_name")(event.target.value)}
              />
            )}
          </FormField>
          <TimezoneField value={values.timezone} onChange={set("timezone")} error={errors.timezone} />
          <ActionError failure={failure} forbidden="Only a platform owner can register a Trust." />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={pending}>
              {pending ? "Registering…" : "Register Trust"}
            </Button>
            <Link href="/trusts" className={buttonClass()}>
              Cancel
            </Link>
          </div>
        </form>
      </Card>
    </div>
  );
}
