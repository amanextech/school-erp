"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, Card, Checkbox, DetailList, FormField, Input, Notice, Section, StatusBadge, Textarea, linkClass } from "@/design-system";
import {
  updateOrganization,
  type Organization,
  type ProfileChanges,
} from "@/lib/api/organizations";
import { emailError, formatDateTime, INSTITUTION_TIME_ZONE, INSTITUTION_TIME_ZONE_LABEL } from "@/lib/format";
import { useAccess } from "@/lib/session";

import { TimezoneNote } from "./common";
import { useTrust } from "./trust-shell";

const FIELDS = [
  "legal_name",
  "display_name",
  "timezone",
  "contact_email",
  "contact_phone",
  "contact_address",
] as const;

type Values = Record<(typeof FIELDS)[number], string>;

const toValues = (trust: Organization) =>
  Object.fromEntries(FIELDS.map((name) => [name, trust[name] ?? ""])) as Values;

export function TrustProfile() {
  const { trust, reload } = useTrust();
  const { can, isPlatformOwner } = useAccess(trust.id);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);

  return (
    <div className="space-y-8">
      {saved && <Notice tone="success">Profile saved.</Notice>}
      {editing && can("organization.manage") ? (
        <ProfileForm
          key={trust.row_version}
          trust={trust}
          reload={reload}
          onClose={(changed) => {
            setEditing(false);
            setSaved(changed);
          }}
        />
      ) : (
        <Section
          title="Profile and contact details"
          actions={
            can("organization.manage") ? (
              <Button
                variant="primary"
                onClick={() => {
                  setSaved(false);
                  setEditing(true);
                }}
              >
                Edit details
              </Button>
            ) : undefined
          }
        >
          <Card>
            <DetailList
              items={[
                ["Legal name", trust.legal_name],
                ["Display name", trust.display_name],
                ["Time zone", <TimezoneNote key="tz" bare zone={trust.timezone} />],
                ["Contact email", trust.contact_email],
                ["Contact phone", trust.contact_phone],
                ["Contact address", trust.contact_address],
              ]}
            />
          </Card>
        </Section>
      )}

      <Section title="Status">
        <Card>
          <div className="flex flex-wrap items-center gap-2 text-sm text-secondary">
            <StatusBadge status={trust.status} />
            <span>Last updated {formatDateTime(trust.updated_at)}.</span>
          </div>
          <p className="mt-2 text-sm text-secondary">
            Only a platform owner can deactivate or reactivate a Trust. Trust ID {trust.id}, record
            version {trust.row_version}.
          </p>
          {isPlatformOwner && (
          <Link
            href={`/trusts/platform?trust=${trust.id}&version=${trust.row_version}`}
            className={`mt-3 inline-block text-sm ${linkClass}`}
          >
            Open platform administration
          </Link>
          )}
        </Card>
      </Section>
    </div>
  );
}

function ProfileForm({
  trust,
  reload,
  onClose,
}: {
  trust: Organization;
  reload: () => Promise<void>;
  onClose: (changed: boolean) => void;
}) {
  const [values, setValues] = useState(() => toValues(trust));
  const [errors, setErrors] = useState<Partial<Values>>({});
  const { pending, failure, run } = useAction();

  const input = (name: keyof Values) => ({
    value: values[name],
    onChange: (event: { target: { value: string } }) =>
      setValues((current) => ({ ...current, [name]: event.target.value })),
  });

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems: Partial<Values> = {};
    if (!values.legal_name.trim()) problems.legal_name = "Enter the legal name.";
    if (!values.display_name.trim()) problems.display_name = "Enter the display name.";
    if (values.contact_email.trim()) problems.contact_email = emailError(values.contact_email);
    const phone = values.contact_phone.trim();
    if (phone && !/^\+?[0-9 ()./-]{5,31}$/.test(phone)) {
      problems.contact_phone = "Use digits, spaces and + ( ) . / - only (at least 5).";
    }
    setErrors(problems);
    if (Object.values(problems).some(Boolean)) return;

    // Send only what changed; an emptied contact detail is cleared.
    const before = toValues(trust);
    const changes: Record<string, string | null> = {};
    for (const name of FIELDS) {
      const next = values[name].trim();
      if (next !== before[name]) changes[name] = next || null;
    }
    if (!Object.keys(changes).length) return onClose(false);

    const result = await run(() =>
      updateOrganization(trust.id, trust.row_version, changes as ProfileChanges),
    );
    if (result?.ok) {
      await reload();
      onClose(true);
    }
  }

  return (
    <Section title="Edit profile and contact details">
      <Card>
        <form onSubmit={submit} noValidate className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Legal name" error={errors.legal_name}>
              {(props) => <Input {...props} maxLength={240} {...input("legal_name")} />}
            </FormField>
            <FormField label="Display name" error={errors.display_name}>
              {(props) => <Input {...props} maxLength={160} {...input("display_name")} />}
            </FormField>
            <div className="space-y-2">
              <TimezoneNote zone={trust.timezone} />
              {/* The one permitted correction for a record older than the IST policy. No other zone is offered. */}
              {trust.timezone !== INSTITUTION_TIME_ZONE && (
                <Checkbox
                  checked={values.timezone === INSTITUTION_TIME_ZONE}
                  onChange={(event) => {
                    const timezone = event.target.checked ? INSTITUTION_TIME_ZONE : trust.timezone;
                    setValues((current) => ({ ...current, timezone }));
                  }}
                >
                  Change to {INSTITUTION_TIME_ZONE_LABEL}
                </Checkbox>
              )}
            </div>
            <FormField label="Contact email" optional error={errors.contact_email}>
              {(props) => (
                <Input {...props} type="email" maxLength={254} {...input("contact_email")} />
              )}
            </FormField>
            <FormField label="Contact phone" optional error={errors.contact_phone}>
              {(props) => <Input {...props} type="tel" maxLength={31} {...input("contact_phone")} />}
            </FormField>
          </div>
          <FormField label="Contact address" optional>
            {(props) => (
              <Textarea {...props} rows={3} maxLength={500} {...input("contact_address")} />
            )}
          </FormField>
          <ActionError
            failure={failure}
            forbidden="You don’t have permission to change this Trust’s details."
            // Reloading replaces the form with the newer record.
            onReload={() => void reload()}
          />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={pending}>
              {pending ? "Saving…" : "Save changes"}
            </Button>
            <Button onClick={() => onClose(false)} disabled={pending}>
              Cancel
            </Button>
          </div>
        </form>
      </Card>
    </Section>
  );
}
