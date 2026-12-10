"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import {
  Button,
  Card,
  DetailList,
  FormField,
  Input,
  Notice,
  PageHeader,
  StatusBadge,
  buttonClass,
} from "@/design-system";
import {
  onboardStandaloneSchool,
  type Organization,
  type School,
} from "@/lib/api/organizations";
import { emailError } from "@/lib/format";
import { newKey } from "@/lib/organization";

import { FirstAdminForm, TimezoneField } from "./common";

const EMPTY = {
  school_code: "",
  legal_name: "",
  display_name: "",
  timezone: "Asia/Kolkata",
  contact_email: "",
  contact_phone: "",
  contact_address: "",
};
type Values = typeof EMPTY;

/**
 * Onboarding a standalone school: one organization with exactly one school.
 *
 * The server does this in resumable steps. If a request is interrupted, sending the same
 * details again with the SAME key finishes the work and never makes a second school, so
 * the key is kept for as long as the details do not change. A new key is made only when
 * the details change, or when the person chooses to start again.
 */
export function OnboardSchool() {
  const [values, setValues] = useState(EMPTY);
  const [errors, setErrors] = useState<Partial<Values>>({});
  const [result, setResult] = useState<{ organization: Organization; school: School } | null>(null);
  const { pending, failure, run, clear } = useAction();
  const attempt = useRef<{ key: string; details: string; body: Parameters<typeof onboardStandaloneSchool>[0] } | null>(null);
  const [retryable, setRetryable] = useState(false);
  // Mirrors `attempt` for rendering: a request has been sent and is not yet settled.
  const [started, setStarted] = useState(false);

  const set = (name: keyof Values) => (value: string) =>
    setValues((current) => ({ ...current, [name]: value }));

  async function send(body: Parameters<typeof onboardStandaloneSchool>[0], key: string) {
    const outcome = await run(() => onboardStandaloneSchool(body, key));
    if (outcome?.ok) {
      setResult(outcome.data);
      // Not finished until the server says so: otherwise the same key finishes it.
      setRetryable(outcome.data.organization.onboarding_status !== "COMPLETE");
    } else if (outcome) {
      setRetryable(["network", "error", "unavailable", "rate_limited"].includes(outcome.kind));
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = {
      school_code: values.school_code.trim(),
      legal_name: values.legal_name.trim(),
      display_name: values.display_name.trim(),
      timezone: values.timezone.trim(),
      contact_email: values.contact_email.trim(),
      contact_phone: values.contact_phone.trim() || null,
      contact_address: values.contact_address.trim() || null,
    };
    const problems: Partial<Values> = {};
    if (!body.school_code) problems.school_code = "Enter a school code.";
    if (!body.legal_name) problems.legal_name = "Enter the legal name.";
    if (!body.display_name) problems.display_name = "Enter the display name.";
    if (!body.timezone) problems.timezone = "Choose a time zone.";
    const email = emailError(body.contact_email);
    if (email) problems.contact_email = email;
    setErrors(problems);
    if (Object.keys(problems).length) return;
    const details = JSON.stringify(body);
    if (attempt.current?.details !== details) attempt.current = { key: newKey(), details, body };
    setStarted(true);
    await send(attempt.current.body, attempt.current.key);
  }

  const complete = result?.organization.onboarding_status === "COMPLETE";

  if (result && complete) {
    return (
      <div className="mx-auto max-w-2xl space-y-4">
        <PageHeader title="School onboarded" />
        <Notice tone="success">
          <strong>{result.school.display_name}</strong> is set up and active.
        </Notice>
        <DetailList
          items={[
            ["School", result.school.display_name],
            ["School code", result.school.school_code],
            ["Organization number", result.organization.id],
            ["Status", <StatusBadge key="s" status={result.organization.status} />],
          ]}
        />
        <Card title="Next: appoint the first administrator">
          <FirstAdminForm organizationId={result.organization.id} />
        </Card>
        <div className="flex flex-wrap gap-2">
          <Link href={`/trusts/${result.organization.id}`} className={buttonClass("primary")}>
            Open the school
          </Link>
          <Button
            onClick={() => {
              setResult(null);
              setValues(EMPTY);
              attempt.current = null;
              setStarted(false);
              setRetryable(false);
              clear();
            }}
          >
            Onboard another school
          </Button>
        </div>
      </div>
    );
  }

  const stuck = started && (retryable || (!!result && !complete));
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <PageHeader
        title="Onboard a standalone school"
        description="Creates the school’s organization and its one school together. Only a platform owner can do this."
      />
      {result && !complete && (
        <Notice tone="warning">
          Setup was started but has not finished, so the school cannot be used yet. Press “Try
          again”: the same request is repeated safely and finishes the setup without making
          anything twice.
        </Notice>
      )}
      <Card>
        <form onSubmit={submit} noValidate className="space-y-4">
          <FormField label="School code" error={errors.school_code} hint="A short, unique code such as VIDYA01.">
            {(props) => <Input {...props} maxLength={40} disabled={stuck} value={values.school_code} onChange={(e) => set("school_code")(e.target.value)} />}
          </FormField>
          <FormField label="Legal name" error={errors.legal_name} hint="As on the registration papers.">
            {(props) => <Input {...props} maxLength={200} disabled={stuck} value={values.legal_name} onChange={(e) => set("legal_name")(e.target.value)} />}
          </FormField>
          <FormField label="Display name" error={errors.display_name} hint="Shown on screens.">
            {(props) => <Input {...props} maxLength={200} disabled={stuck} value={values.display_name} onChange={(e) => set("display_name")(e.target.value)} />}
          </FormField>
          <TimezoneField value={values.timezone} onChange={set("timezone")} error={errors.timezone} disabled={stuck} />
          <FormField label="Contact email" error={errors.contact_email}>
            {(props) => <Input {...props} type="email" maxLength={254} disabled={stuck} value={values.contact_email} onChange={(e) => set("contact_email")(e.target.value)} />}
          </FormField>
          <FormField label="Contact phone" optional>
            {(props) => <Input {...props} type="tel" maxLength={32} disabled={stuck} value={values.contact_phone} onChange={(e) => set("contact_phone")(e.target.value)} />}
          </FormField>
          <FormField label="Address" optional>
            {(props) => <Input {...props} maxLength={500} disabled={stuck} value={values.contact_address} onChange={(e) => set("contact_address")(e.target.value)} />}
          </FormField>
          <ActionError failure={failure} forbidden="Only a platform owner can onboard a school." />
          {failure?.kind === "conflict" && (
            <p className="text-sm text-secondary">
              If this school was already onboarded, open it from the list of organizations
              instead of submitting it again.
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={pending}>
              {pending ? "Working…" : stuck ? "Try again" : "Onboard school"}
            </Button>
            {stuck && (
              <Button
                disabled={pending}
                onClick={() => {
                  attempt.current = null;
                  setStarted(false);
                  setRetryable(false);
                  setResult(null);
                  clear();
                }}
              >
                Change the details
              </Button>
            )}
            <Link href="/trusts" className={buttonClass()}>
              Cancel
            </Link>
          </div>
          {stuck && (
            <p className="text-xs text-secondary">
              Changing the details starts a new request. An unfinished earlier setup stays
              pending and unusable until it is finished or removed by support.
            </p>
          )}
        </form>
      </Card>
    </div>
  );
}
