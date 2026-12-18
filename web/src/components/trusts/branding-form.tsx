"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Checkbox, FormDialog, FormField, Input, Notice, Select, Textarea } from "@/design-system";
import {
  activateBranding,
  createBranding,
  retireBranding,
  updateBranding,
  type BrandingInput,
  type BrandingProfile,
  type LogoVersion,
} from "@/lib/api/trust-branding";

import { period, typeName } from "./branding-common";
import { dayLabel } from "./legal-common";

const HEX = /^#[0-9A-Fa-f]{6}$/;
const LAYOUTS = [
  ["", "Not set"],
  ["STANDARD", "Standard"],
  ["CENTERED", "Centered"],
  ["LEFT_ALIGNED", "Left aligned"],
] as const;

type Form = {
  display_name: string;
  secondary_display_name: string;
  tagline: string;
  primary_color_hex: string;
  secondary_color_hex: string;
  accent_color_hex: string;
  logo_version_id: string;
  website: string;
  header_text: string;
  footer_text: string;
  layout: string;
  effective_from: string;
  effective_to: string;
  change_reason: string;
};

const fromProfile = (p: BrandingProfile | null): Form => ({
  display_name: p?.display_name ?? "",
  secondary_display_name: p?.secondary_display_name ?? "",
  tagline: p?.tagline ?? "",
  primary_color_hex: p?.primary_color_hex ?? "",
  secondary_color_hex: p?.secondary_color_hex ?? "",
  accent_color_hex: p?.accent_color_hex ?? "",
  logo_version_id: p?.logo_version_id ? String(p.logo_version_id) : "",
  website: typeof p?.contact_override_json?.website === "string" ? p.contact_override_json.website : "",
  header_text: p?.header_text ?? "",
  footer_text: p?.footer_text ?? "",
  layout: typeof p?.letterhead_json?.layout === "string" ? p.letterhead_json.layout : "",
  effective_from: "",
  effective_to: "",
  change_reason: "",
});

/**
 * A new draft version, or an edit of a draft. An activated version is never edited: a change is a new
 * version (the form then starts from the version being replaced). The server checks every value.
 */
export function BrandingFormDialog({
  trustId, mode, logos, today, onClose, onDone,
}: {
  trustId: number;
  mode: { kind: "create"; from: BrandingProfile | null } | { kind: "edit"; profile: BrandingProfile };
  logos: LogoVersion[];
  /** The date the server reported for this Trust; only a suggestion for the new version's start. */
  today: string | null;
  onClose: () => void;
  onDone: (p: BrandingProfile, message: string) => void;
}) {
  const editing = mode.kind === "edit";
  const source = editing ? mode.profile : mode.from;
  const [f, setF] = useState<Form>(() => {
    const base = fromProfile(source);
    return editing
      ? { ...base, effective_from: mode.profile.effective_from, effective_to: mode.profile.effective_to ?? "", change_reason: mode.profile.change_reason }
      : { ...base, effective_from: today ?? "" };
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof Form) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const t = (v: string) => v.trim() || null;

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.display_name.trim()) p.display_name = "Enter the display name.";
    for (const k of ["primary_color_hex", "secondary_color_hex", "accent_color_hex"] as const) {
      if (f[k].trim() && !HEX.test(f[k].trim())) p[k] = "Use the form #RRGGBB, for example #1F4E79.";
    }
    if (f.website.trim() && !/^https?:\/\/\S+$/i.test(f.website.trim())) p.website = "Enter an address starting with http:// or https://.";
    if (!f.effective_from) p.effective_from = "Choose the date this branding takes effect.";
    if (f.effective_to && f.effective_from && f.effective_to <= f.effective_from) p.effective_to = "The end date must be after the start date.";
    if (!f.change_reason.trim()) p.change_reason = "Give the reason for this version.";
    setErrors(p);
    if (Object.keys(p).length) return;

    const keep = { ...(source?.letterhead_json ?? {}) };
    if (f.layout) keep.layout = f.layout;
    else delete keep.layout;
    const body = {
      display_name: f.display_name.trim(),
      secondary_display_name: t(f.secondary_display_name),
      tagline: t(f.tagline),
      primary_color_hex: t(f.primary_color_hex),
      secondary_color_hex: t(f.secondary_color_hex),
      accent_color_hex: t(f.accent_color_hex),
      logo_version_id: f.logo_version_id ? Number(f.logo_version_id) : null,
      website: t(f.website),
      header_text: t(f.header_text),
      footer_text: t(f.footer_text),
      letterhead_json: Object.keys(keep).length ? keep : null,
      effective_from: f.effective_from,
      effective_to: f.effective_to || null,
      change_reason: f.change_reason.trim(),
    };
    const r = await run(() =>
      editing
        ? updateBranding(trustId, mode.profile.id, { ...body, expected_row_version: mode.profile.row_version })
        : createBranding(trustId, body as BrandingInput & { letterhead_json: Record<string, unknown> | null }),
    );
    if (r?.ok) {
      onDone(
        r.data,
        editing
          ? `Draft version ${r.data.version_number} saved. It applies only after it is activated.`
          : `Draft version ${r.data.version_number} created. It applies only after it is activated.`,
      );
    }
  }

  const colour = (key: "primary_color_hex" | "secondary_color_hex" | "accent_color_hex", label: string) => (
    <FormField label={label} optional error={errors[key]} hint="#RRGGBB">
      {(p) => <Input {...p} maxLength={7} value={f[key]} onChange={set(key)} />}
    </FormField>
  );

  return (
    <FormDialog
      title={editing ? `Edit draft version ${mode.profile.version_number}` : mode.from ? "New branding version" : "Create branding"}
      submitLabel={editing ? "Save draft" : "Create draft"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        {editing
          ? "Only a draft can be edited."
          : "A change is recorded as a new version; earlier versions are kept unchanged. The draft applies only after it is activated."}{" "}
        Branding sets how the institution is presented. It never changes the legal name, registration, address or contact
        details, which are kept under Legal Entity &amp; Registration.
      </p>
      <FormField label="Display name" error={errors.display_name} hint="The name shown on official presentation.">
        {(p) => <Input {...p} maxLength={160} value={f.display_name} onChange={set("display_name")} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Secondary display name" optional>
          {(p) => <Input {...p} maxLength={160} value={f.secondary_display_name} onChange={set("secondary_display_name")} />}
        </FormField>
        <FormField label="Tagline" optional>
          {(p) => <Input {...p} maxLength={200} value={f.tagline} onChange={set("tagline")} />}
        </FormField>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {colour("primary_color_hex", "Primary colour")}
        {colour("secondary_color_hex", "Secondary colour")}
        {colour("accent_color_hex", "Accent colour")}
      </div>
      <FormField label="Logo" optional hint="Upload logos under Logo and Presentation Identity, then choose one here.">
        {(p) => (
          <Select {...p} value={f.logo_version_id} onChange={set("logo_version_id")}>
            <option value="">No logo</option>
            {logos.map((l) => (
              <option key={l.version_id} value={l.version_id}>
                {`Logo version ${l.version_number} (${typeName(l.media_type)}, ${dayLabel(l.uploaded_at)})`}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Website" optional error={errors.website}>
        {(p) => <Input {...p} maxLength={300} value={f.website} onChange={set("website")} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Header text" optional>
          {(p) => <Textarea {...p} rows={2} maxLength={500} value={f.header_text} onChange={set("header_text")} />}
        </FormField>
        <FormField label="Footer text" optional>
          {(p) => <Textarea {...p} rows={2} maxLength={500} value={f.footer_text} onChange={set("footer_text")} />}
        </FormField>
      </div>
      <FormField label="Letterhead layout" optional>
        {(p) => (
          <Select {...p} value={f.layout} onChange={set("layout")}>
            {LAYOUTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
        )}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Effective from" error={errors.effective_from}>
          {(p) => <Input {...p} type="date" value={f.effective_from} onChange={set("effective_from")} />}
        </FormField>
        <FormField label="Effective to" optional error={errors.effective_to}>
          {(p) => <Input {...p} type="date" value={f.effective_to} onChange={set("effective_to")} />}
        </FormField>
      </div>
      <FormField label="Reason for this version" error={errors.change_reason}>
        {(p) => <Textarea {...p} rows={2} maxLength={500} value={f.change_reason} onChange={set("change_reason")} />}
      </FormField>
      <ActionError failure={failure} forbidden="You do not have permission to manage Trust branding." />
    </FormDialog>
  );
}

/** Activate a draft. Overlapping an earlier active version is refused unless the user chooses to replace it. */
export function ActivateDialog({
  trustId, profile, onClose, onDone,
}: {
  trustId: number;
  profile: BrandingProfile;
  onClose: () => void;
  onDone: (p: BrandingProfile, message: string) => void;
}) {
  const [replace, setReplace] = useState(false);
  const { pending, failure, run } = useAction();
  async function submit() {
    const r = await run(() => activateBranding(trustId, profile.id, { expected_row_version: profile.row_version, replace_active: replace }));
    if (r?.ok) {
      onDone(r.data, `Version ${r.data.version_number} activated. It applies from ${dayLabel(r.data.effective_from)}.`);
    }
  }
  return (
    <FormDialog title={`Activate version ${profile.version_number}`} submitLabel="Activate" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <Notice>
        This version applies {period(profile)}. An activated version is never edited afterwards; a later change is a new
        version. A version with a future start date is scheduled and does not apply before then.
      </Notice>
      <Checkbox
        checked={replace}
        onChange={(e) => setReplace(e.target.checked)}
        hint="Needed when this period overlaps an earlier active version. Without it, an overlap is refused and nothing changes."
      >
        End the earlier active version when this one starts
      </Checkbox>
      <ActionError failure={failure} forbidden="You do not have permission to manage Trust branding." />
    </FormDialog>
  );
}

export function RetireDialog({
  trustId, profile, onClose, onDone,
}: {
  trustId: number;
  profile: BrandingProfile;
  onClose: () => void;
  onDone: (p: BrandingProfile, message: string) => void;
}) {
  const { pending, failure, run } = useAction();
  async function submit() {
    const r = await run(() => retireBranding(trustId, profile.id, { expected_row_version: profile.row_version }));
    if (r?.ok) onDone(r.data, `Version ${r.data.version_number} retired. The record is kept in the history.`);
  }
  return (
    <FormDialog title={`Retire version ${profile.version_number}`} submitLabel="Retire" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Only a draft or a version that has not started yet can be retired. The version is kept in the history; nothing is
        deleted.
      </p>
      <p className="text-sm font-medium text-heading">{`Version ${profile.version_number}: ${profile.display_name}, ${period(profile)}`}</p>
      <ActionError failure={failure} forbidden="You do not have permission to manage Trust branding." />
    </FormDialog>
  );
}
