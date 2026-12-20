"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { LogoPreview, StateBadge, Swatch, period, versionState, type VersionState } from "@/components/trusts/branding-common";
import { SchoolResultView } from "@/components/trusts/branding-logo";
import { UploadRules } from "@/components/trusts/document-common";
import { dayLabel } from "@/components/trusts/legal-common";
import {
  Badge,
  Button,
  Checkbox,
  DataTable,
  DetailList,
  Dialog,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  PanelTabs,
  Section,
  Select,
  TabPanel,
  Textarea,
  linkClass,
} from "@/design-system";
import {
  activateSchoolBrandingProfile,
  createSchoolBrandingProfile,
  listSchoolBrandingProfiles,
  retireSchoolBrandingProfile,
  type SchoolBrandingProfile,
} from "@/lib/api/school-branding";
import type { ApiResult } from "@/lib/api/client";
import { listCommitteeAppointments, listCommitteePeople, listCommittees } from "@/lib/api/school-committees";
import { createSchoolDocument, getSchoolDocument, listSchoolDocuments, type SchoolDocumentDetail, type SchoolDocumentItem } from "@/lib/api/school-documents";
import { downloadSchoolEffectiveLogo, getSchoolEffectiveBranding, type SchoolEffectiveBranding } from "@/lib/api/trust-branding";
import { todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { useSchoolCompliance } from "./compliance-common";
import { documentHref } from "./document-link";
import { fileProblem } from "./document-rules";

const HEX = /^#[0-9A-Fa-f]{6}$/;
const LOGO_MEDIA = ["image/png", "image/jpeg"];
const LAYOUTS = [
  ["", "Not set"],
  ["STANDARD", "Standard"],
  ["CENTERED", "Centered"],
  ["LEFT_ALIGNED", "Left aligned"],
] as const;

type TabId = "current" | "logo" | "history";
const TABS: { id: TabId; label: string }[] = [
  { id: "current", label: "Current Branding" },
  { id: "logo", label: "School Logo" },
  { id: "history", label: "Branding History" },
];

const str = (json: Record<string, unknown> | null, key: string) => (typeof json?.[key] === "string" ? (json[key] as string) : "");

/**
 * Presentation branding of one School: what applies today (the server resolves the School's own values
 * over the Trust's), the School's logo, and every version. Legal identity is kept elsewhere and is
 * never changed here.
 */
export function SchoolBranding() {
  const { orgId, schoolId, schoolName } = useSchoolCompliance();
  return (
    <div className="space-y-4">
      {schoolName && <p className="text-sm text-secondary">School: {schoolName}</p>}
      {/* Keyed so that nothing loaded or selected for one School survives a switch. */}
      <Workspace key={`${orgId}-${schoolId}`} />
    </div>
  );
}

type Dialogs =
  | { kind: "form"; from: SchoolBrandingProfile | null }
  | { kind: "activate"; profile: SchoolBrandingProfile }
  | { kind: "retire"; profile: SchoolBrandingProfile }
  | { kind: "view"; profile: SchoolBrandingProfile }
  | { kind: "upload" };

function Workspace() {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const canManage = can("branding.manage");
  const [tab, setTab] = useState<TabId>("current");
  const [round, setRound] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialogs | null>(null);
  const effective = useResource(() => getSchoolEffectiveBranding(orgId, schoolId), `school-brand-effective-${orgId}-${schoolId}-${round}`);
  const list = useResource(() => listSchoolBrandingProfiles(orgId, schoolId), `school-brand-list-${orgId}-${schoolId}-${round}`);

  const changed = (message: string) => {
    setDialog(null);
    setNotice(message);
    setRound((n) => n + 1);
  };
  const asOf = effective.resource.state === "ready" ? effective.resource.data.as_of : null;
  const inEffectId = effective.resource.state === "ready" ? effective.resource.data.school_profile_id : null;

  return (
    <div className="space-y-5">
      <Notice>
        This is how the School presents itself on future documents. It never changes the School’s legal name, registration,
        address or affiliations, and it does not change the VEENAKSHARA application’s own appearance.
      </Notice>
      {!canManage && <Notice>You can view branding. Changing it needs the School branding management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <PanelTabs label="School branding sections" idPrefix="school-brand" tabs={TABS} value={tab} onChange={setTab} />
      <TabPanel idPrefix="school-brand" id={tab}>
        {tab === "current" && (
          <Current
            effective={effective}
            list={list}
            canManage={canManage}
            round={round}
            onNew={(from) => setDialog({ kind: "form", from })}
            onHistory={() => setTab("history")}
          />
        )}
        {tab === "logo" && <LogoTab round={round} onUpload={() => setDialog({ kind: "upload" })} />}
        {tab === "history" && (
          <History
            list={list}
            canManage={canManage}
            asOf={asOf}
            inEffectId={inEffectId}
            onNew={() => setDialog({ kind: "form", from: null })}
            onAction={setDialog}
          />
        )}
      </TabPanel>
      {dialog?.kind === "form" && (
        <ProfileDialog from={dialog.from} today={asOf} round={round} onClose={() => setDialog(null)} onDone={changed} />
      )}
      {dialog?.kind === "activate" && <ActivateDialog profile={dialog.profile} onClose={() => setDialog(null)} onDone={changed} />}
      {dialog?.kind === "retire" && <RetireDialog profile={dialog.profile} onClose={() => setDialog(null)} onDone={changed} />}
      {dialog?.kind === "upload" && <LogoUploadDialog onClose={() => setDialog(null)} onDone={changed} />}
      {dialog?.kind === "view" && (
        <VersionView profile={dialog.profile} state={versionState(dialog.profile, inEffectId, asOf)} onClose={() => setDialog(null)} />
      )}
    </div>
  );
}

type Res<T> = ReturnType<typeof useResource<T>>;

function Current({
  effective,
  list,
  canManage,
  round,
  onNew,
  onHistory,
}: {
  effective: Res<SchoolEffectiveBranding>;
  list: Res<{ items: SchoolBrandingProfile[] }>;
  canManage: boolean;
  round: number;
  onNew: (from: SchoolBrandingProfile | null) => void;
  onHistory: () => void;
}) {
  const { orgId, schoolId } = useSchoolCompliance();
  return (
    <ResourceView resource={effective.resource} onRetry={effective.retry} label="Loading branding">
      {(data) => {
        const items = list.resource.state === "ready" ? list.resource.data.items : [];
        const own = items.find((p) => p.id === data.school_profile_id) ?? null;
        const scheduled = items.filter((p) => p.status === "ACTIVE" && p.effective_from > data.as_of);
        const drafts = items.filter((p) => p.status === "DRAFT");
        return (
          <div className="space-y-5">
            <Section
              title="Branding that applies today"
              description={`As of ${dayLabel(data.as_of)}. The server resolves each value from the School’s own branding first, then the Trust’s.`}
              actions={canManage ? <Button variant="primary" onClick={() => onNew(own)}>New branding version</Button> : undefined}
            >
              <div className="space-y-4">
                {data.school_profile_id === null && (
                  <Notice>
                    {data.trust_profile_id === null
                      ? "Neither the School nor its Trust has branding in effect. Documents use the School’s own name."
                      : "The School has no branding of its own in effect, so the Trust’s branding applies where it sets a value."}
                  </Notice>
                )}
                {own && (
                  <p className="text-sm text-secondary">
                    {`School version ${own.version_number}, “${own.profile_name}”, ${period(own)}.`}
                  </p>
                )}
                {own?.signatories_json && own.signatories_json.length > 0 && (
                  <DetailList
                    items={[["Authorized signatories", own.signatories_json.map((x) => `${x.name}, ${x.designation}`).join("\n")]]}
                  />
                )}
                <SchoolResultView trustId={orgId} schoolId={schoolId} data={data} version={round} />
              </div>
            </Section>
            {scheduled.length > 0 && (
              <Section title="Scheduled branding" description="Active versions that start later. They do not apply before their start date.">
                <ul className="space-y-2 text-sm">
                  {scheduled.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-center gap-2">
                      <Badge tone="blue">Scheduled</Badge>
                      <span className="font-medium text-heading">{`Version ${p.version_number}: ${p.profile_name}`}</span>
                      <span className="text-secondary">{`starts ${dayLabel(p.effective_from)}`}</span>
                    </li>
                  ))}
                </ul>
              </Section>
            )}
            {drafts.length > 0 && (
              <Notice>
                {`${drafts.length} draft ${drafts.length === 1 ? "version is" : "versions are"} waiting to be activated. `}
                <Button onClick={onHistory}>Open Branding History</Button>
              </Notice>
            )}
          </div>
        );
      }}
    </ResourceView>
  );
}

function History({
  list,
  canManage,
  asOf,
  inEffectId,
  onNew,
  onAction,
}: {
  list: Res<{ items: SchoolBrandingProfile[] }>;
  canManage: boolean;
  asOf: string | null;
  inEffectId: number | null;
  onNew: () => void;
  onAction: (d: Dialogs) => void;
}) {
  return (
    <Section
      title="Branding versions"
      description="Every version, newest first. A version is never edited or deleted; a change is a new version."
      actions={canManage ? <Button variant="primary" onClick={onNew}>Create branding</Button> : undefined}
    >
      <ResourceView resource={list.resource} onRetry={list.retry} label="Loading branding history">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No School branding versions yet">
              {canManage ? "Create the first version, or rely on the Trust’s branding." : "The School has no branding of its own."}
            </EmptyState>
          ) : (
            <DataTable
              label="Branding versions"
              rows={[...data.items].sort((a, b) => b.version_number - a.version_number)}
              rowKey={(p) => p.id}
              columns={[
                { header: "Version", cell: (p) => `Version ${p.version_number}` },
                { header: "Name", cell: (p) => <span className="font-medium text-heading">{p.profile_name}</span> },
                { header: "Status", cell: (p) => <StateBadge state={versionState(p, inEffectId, asOf)} /> },
                { header: "Effective", cell: (p) => period(p) },
                { header: "Reason", cell: (p) => p.change_reason },
                { header: "Logo", cell: (p) => (p.logo_version_id ? "Included" : "None") },
                {
                  header: "Actions",
                  align: "right",
                  cell: (p) => {
                    const state = versionState(p, inEffectId, asOf);
                    return (
                      <span className="flex flex-wrap justify-end gap-2">
                        <Button onClick={() => onAction({ kind: "view", profile: p })} aria-label={`View version ${p.version_number}`}>View</Button>
                        {canManage && state === "DRAFT" && (
                          <Button variant="primary" onClick={() => onAction({ kind: "activate", profile: p })} aria-label={`Activate version ${p.version_number}`}>Activate</Button>
                        )}
                        {canManage && (state === "DRAFT" || state === "SCHEDULED") && (
                          <Button onClick={() => onAction({ kind: "retire", profile: p })} aria-label={`Retire version ${p.version_number}`}>Retire</Button>
                        )}
                        {canManage && (
                          <Button onClick={() => onAction({ kind: "form", from: p })} aria-label={`New version from version ${p.version_number}`}>New version from this</Button>
                        )}
                      </span>
                    );
                  },
                },
              ]}
            />
          )
        }
      </ResourceView>
    </Section>
  );
}

function VersionView({ profile, state, onClose }: { profile: SchoolBrandingProfile; state: VersionState; onClose: () => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  return (
    <Dialog title={`Branding version ${profile.version_number}`} onClose={onClose}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <StateBadge state={state} />
          <span className="text-sm text-secondary">Read-only record.</span>
        </div>
        {profile.logo_document_id ? (
          <p className="text-sm">
            <Link className={linkClass} href={documentHref(orgId, schoolId, profile.logo_document_id)}>
              {`Open the logo document (version ${profile.logo_version_id ?? "current"})`}
            </Link>
          </p>
        ) : (
          <p className="text-sm text-secondary">No logo in this version.</p>
        )}
        <DetailList
          items={[
            ["Name", profile.profile_name],
            ["Display title", profile.official_title_override],
            ["Secondary display name", profile.secondary_display_name],
            ["Tagline", profile.tagline],
            ["Effective", period(profile)],
            ["Website", str(profile.contact_override_json, "website")],
            ["Telephone", str(profile.contact_override_json, "phone")],
            ["Email", str(profile.contact_override_json, "email")],
            ["Address", Array.isArray(profile.contact_override_json?.address_lines) ? (profile.contact_override_json.address_lines as string[]).join("\n") : ""],
            ["Header text", profile.header_text],
            ["Footer text", profile.footer_text],
            ["Letterhead layout", str(profile.letterhead_json, "layout")],
            ["Authorized signatories", (profile.signatories_json ?? []).map((s) => `${s.name}, ${s.designation}${s.appointment_id ? " (linked to a committee appointment)" : ""}`).join("\n")],
            ["Reason", profile.change_reason],
          ]}
        />
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <Swatch label="Primary" hex={profile.primary_color_hex} />
          <Swatch label="Secondary" hex={profile.secondary_color_hex} />
          <Swatch label="Accent" hex={profile.accent_color_hex} />
        </div>
        <div className="flex justify-end"><Button onClick={onClose}>Close</Button></div>
      </div>
    </Dialog>
  );
}

/** The School's logo documents (category Brand logo). The files, versions and scans are School documents. */
function LogoTab({ round, onUpload }: { round: number; onUpload: () => void }) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const viewDocuments = can("document.view");
  const logos = useResource(
    async () => (viewDocuments ? listSchoolDocuments(orgId, schoolId, { category: "BRAND_LOGO" }) : { ok: true as const, data: { items: [] as SchoolDocumentItem[] } }),
    `school-logos-${orgId}-${schoolId}-${viewDocuments}-${round}`,
  );
  return (
    <div className="space-y-5">
      <Section
        title="Logo in effect"
        description="The logo that applies today, whether it is the School’s own or the Trust’s."
      >
        <LogoPreview
          load={() => downloadSchoolEffectiveLogo(orgId, schoolId)}
          loadKey={`school-logo-${orgId}-${schoolId}-${round}`}
          alt="Logo that applies to this School"
          empty="No logo applies to this School."
        />
      </Section>
      <Section
        title="School logo documents"
        description="Logos are School documents with the category Brand logo, so they share the same versions, file checks and security scan."
        actions={can("document.manage") ? <Button onClick={onUpload}>Upload logo</Button> : undefined}
      >
        {!viewDocuments ? (
          <Notice>Viewing logo documents needs the document viewing permission.</Notice>
        ) : (
          <ResourceView resource={logos.resource} onRetry={logos.retry} label="Loading logos">
            {({ items }) =>
              items.length === 0 ? (
                <EmptyState title="No School logo uploaded">
                  {can("document.manage") ? "Upload a PNG or JPEG logo, then choose it in a branding version." : "No logo has been uploaded for this School."}
                </EmptyState>
              ) : (
                <DataTable
                  label="School logo documents"
                  rows={items}
                  rowKey={(i) => i.document.id}
                  columns={[
                    {
                      header: "Logo",
                      cell: (i) => (
                        <Link className={linkClass} href={documentHref(orgId, schoolId, i.document.id)}>{i.document.title}</Link>
                      ),
                    },
                    { header: "Status", cell: (i) => (i.document.status === "ACTIVE" ? "Active" : "Retired") },
                    { header: "Current version", cell: (i) => `Version ${i.document.current_version_number}` },
                  ]}
                />
              )
            }
          </ResourceView>
        )}
      </Section>
    </div>
  );
}

function LogoUploadDialog({ onClose, onDone }: { onClose: () => void; onDone: (message: string) => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!title.trim()) p.title = "Enter a title for the logo.";
    const problem = fileProblem(file) ?? (file && file.type && !LOGO_MEDIA.includes(file.type) ? "A logo must be a PNG or JPEG image." : undefined);
    if (problem) p.file = problem;
    setErrors(p);
    if (Object.keys(p).length || !file) return;
    const result = await run(() => createSchoolDocument(orgId, schoolId, { category: "BRAND_LOGO", title: title.trim(), file }));
    if (result?.ok) onDone("Logo uploaded. It can be chosen once its security scan allows it.");
  }

  return (
    <FormDialog title="Upload logo" submitLabel="Upload logo" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The logo is stored as a School document in the category Brand logo. It is checked on the server, and it can be used
        in branding only after its security scan allows it.
      </p>
      <FormField label="Title" error={errors.title}>
        {(props) => <Input {...props} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />}
      </FormField>
      <UploadRules options={{ allowed_media_types: LOGO_MEDIA, max_upload_bytes: 5 * 1024 * 1024 }} />
      <FormField label="Logo file" error={errors.file}>
        {(props) => <Input {...props} type="file" accept={LOGO_MEDIA.join(",")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to add documents." />
    </FormDialog>
  );
}

type Form = {
  profile_name: string;
  title: string;
  secondary: string;
  tagline: string;
  primary: string;
  secondaryHex: string;
  accent: string;
  document: string;
  version: string;
  phone: string;
  email: string;
  website: string;
  address: string;
  header: string;
  footer: string;
  layout: string;
  from: string;
  to: string;
  reason: string;
};

const seed = (p: SchoolBrandingProfile | null, today: string | null): Form => ({
  profile_name: p?.profile_name ?? "",
  title: p?.official_title_override ?? "",
  secondary: p?.secondary_display_name ?? "",
  tagline: p?.tagline ?? "",
  primary: p?.primary_color_hex ?? "",
  secondaryHex: p?.secondary_color_hex ?? "",
  accent: p?.accent_color_hex ?? "",
  document: p?.logo_document_id ? String(p.logo_document_id) : "",
  version: p?.logo_version_id ? String(p.logo_version_id) : "",
  phone: str(p?.contact_override_json ?? null, "phone"),
  email: str(p?.contact_override_json ?? null, "email"),
  website: str(p?.contact_override_json ?? null, "website"),
  address: Array.isArray(p?.contact_override_json?.address_lines) ? (p.contact_override_json.address_lines as string[]).join("\n") : "",
  header: p?.header_text ?? "",
  footer: p?.footer_text ?? "",
  layout: str(p?.letterhead_json ?? null, "layout"),
  from: today ?? "",
  to: "",
  reason: "",
});

/** A new draft. A recorded version is never edited: a change starts a new version from the one being replaced. */
function ProfileDialog({
  from,
  today,
  round,
  onClose,
  onDone,
}: {
  from: SchoolBrandingProfile | null;
  today: string | null;
  round: number;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [f, setF] = useState<Form>(() => seed(from, today));
  // Signatories carried over from the version this one starts from; changing them records a new version.
  const [signatories, setSignatories] = useState<Signatory[]>(() => from?.signatories_json ?? []);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof Form) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const t = (v: string) => v.trim() || null;
  const viewDocuments = can("document.view");
  const logos = useResource(
    async () => (viewDocuments ? listSchoolDocuments(orgId, schoolId, { category: "BRAND_LOGO", status: "ACTIVE" }) : { ok: true as const, data: { items: [] as SchoolDocumentItem[] } }),
    `school-brand-logos-${orgId}-${schoolId}-${viewDocuments}-${round}`,
  );
  const detail = useResource<SchoolDocumentDetail | null>(
    async () => (f.document ? getSchoolDocument(orgId, schoolId, Number(f.document)) : { ok: true as const, data: null }),
    `school-brand-logo-versions-${orgId}-${schoolId}-${f.document}`,
  );
  const logoItems = logos.resource.state === "ready" ? logos.resource.data.items : [];
  const versions = detail.resource.state === "ready" ? (detail.resource.data?.versions ?? []).filter((v) => LOGO_MEDIA.includes(v.media_type)) : [];

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.profile_name.trim()) p.profile_name = "Enter a name for this version.";
    for (const [k, v] of [["primary", f.primary], ["secondaryHex", f.secondaryHex], ["accent", f.accent]] as const) {
      if (v.trim() && !HEX.test(v.trim())) p[k] = "Use the form #RRGGBB, for example #1F4E79.";
    }
    if (f.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(f.email.trim())) p.email = "Enter a valid email address.";
    if (f.website.trim() && !/^https?:\/\/\S+$/i.test(f.website.trim())) p.website = "Enter an address starting with http:// or https://.";
    if (!f.from) p.from = "Choose the date this branding takes effect.";
    if (f.to && f.from && f.to <= f.from) p.to = "The end date must be after the start date.";
    if (!f.reason.trim()) p.reason = "Give the reason for this version.";
    setErrors(p);
    if (Object.keys(p).length) return;

    const contact: Record<string, unknown> = {};
    if (f.phone.trim()) contact.phone = f.phone.trim();
    if (f.email.trim()) contact.email = f.email.trim();
    if (f.website.trim()) contact.website = f.website.trim();
    const lines = f.address.split("\n").map((l) => l.trim()).filter(Boolean);
    if (lines.length) contact.address_lines = lines;
    const result = await run(() =>
      createSchoolBrandingProfile(orgId, schoolId, {
        profile_name: f.profile_name.trim(),
        official_title_override: t(f.title),
        secondary_display_name: t(f.secondary),
        tagline: t(f.tagline),
        primary_color_hex: t(f.primary),
        secondary_color_hex: t(f.secondaryHex),
        accent_color_hex: t(f.accent),
        logo_document_id: f.document ? Number(f.document) : null,
        logo_version_id: f.document && f.version ? Number(f.version) : null,
        header_text: t(f.header),
        footer_text: t(f.footer),
        letterhead_json: f.layout ? { layout: f.layout } : null,
        contact_override_json: Object.keys(contact).length ? contact : null,
        signatories_json: signatories.length ? signatories : null,
        effective_from: f.from,
        effective_to: f.to || null,
        change_reason: f.reason.trim(),
      }),
    );
    if (result?.ok) onDone(`Draft version ${result.data.version_number} created. It applies only after it is activated.`);
  }

  const colour = (key: "primary" | "secondaryHex" | "accent", label: string) => (
    <FormField label={label} optional error={errors[key]} hint="#RRGGBB">
      {(p) => <Input {...p} maxLength={7} value={f[key]} onChange={set(key)} />}
    </FormField>
  );

  return (
    <FormDialog
      title={from ? "New branding version" : "Create branding"}
      submitLabel="Create draft"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        {from ? "This starts from the version you chose; that version is kept unchanged. " : ""}
        The draft applies only after it is activated. Anything left empty falls back to the Trust’s branding where the
        Trust sets it. Branding never changes the legal name, registration, address or affiliations.
      </p>
      <FormField label="Name of this version" error={errors.profile_name}>
        {(p) => <Input {...p} maxLength={160} value={f.profile_name} onChange={set("profile_name")} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Display title" optional hint="Shown in place of the School’s display name on documents.">
          {(p) => <Input {...p} maxLength={200} value={f.title} onChange={set("title")} />}
        </FormField>
        <FormField label="Secondary display name" optional>
          {(p) => <Input {...p} maxLength={160} value={f.secondary} onChange={set("secondary")} />}
        </FormField>
      </div>
      <FormField label="Tagline" optional>
        {(p) => <Input {...p} maxLength={200} value={f.tagline} onChange={set("tagline")} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-3">
        {colour("primary", "Primary colour")}
        {colour("secondaryHex", "Secondary colour")}
        {colour("accent", "Accent colour")}
      </div>
      {viewDocuments ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="Logo" optional hint="Upload logos under School Logo, then choose one here.">
            {(p) => (
              <Select {...p} value={f.document} onChange={(e) => setF({ ...f, document: e.target.value, version: "" })}>
                <option value="">{logos.resource.state === "loading" ? "Loading…" : "No School logo"}</option>
                {logoItems.map(({ document: d }) => (
                  <option key={d.id} value={d.id}>{d.title}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Logo version" optional>
            {(p) => (
              <Select {...p} value={f.version} onChange={set("version")} disabled={!versions.length}>
                <option value="">Current version</option>
                {versions.map((v) => (
                  <option key={v.id} value={v.id} disabled={v.scan_status === "REJECTED"}>
                    {`Version ${v.version_number}${v.scan_status === "REJECTED" ? " (rejected by scan)" : v.scan_status === "UNSCANNED" ? " (not scanned)" : ""}`}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
      ) : (
        <Notice>Choosing a logo needs the document viewing permission. The logo is kept as in the version this one starts from.</Notice>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Telephone" optional>
          {(p) => <Input {...p} type="tel" maxLength={32} value={f.phone} onChange={set("phone")} />}
        </FormField>
        <FormField label="Email" optional error={errors.email}>
          {(p) => <Input {...p} type="email" maxLength={254} value={f.email} onChange={set("email")} />}
        </FormField>
        <FormField label="Website" optional error={errors.website}>
          {(p) => <Input {...p} maxLength={300} value={f.website} onChange={set("website")} />}
        </FormField>
        <FormField label="Letterhead layout" optional>
          {(p) => (
            <Select {...p} value={f.layout} onChange={set("layout")}>
              {LAYOUTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
          )}
        </FormField>
      </div>
      <FormField label="Address for documents" optional hint="One line per row. Presentation only; the legal address is not changed.">
        {(p) => <Textarea {...p} rows={3} maxLength={500} value={f.address} onChange={set("address")} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Header text" optional>
          {(p) => <Textarea {...p} rows={2} maxLength={500} value={f.header} onChange={set("header")} />}
        </FormField>
        <FormField label="Footer text" optional>
          {(p) => <Textarea {...p} rows={2} maxLength={500} value={f.footer} onChange={set("footer")} />}
        </FormField>
      </div>
      <SignatoryEditor value={signatories} onChange={setSignatories} />
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Effective from" error={errors.from}>
          {(p) => <Input {...p} type="date" value={f.from} onChange={set("from")} />}
        </FormField>
        <FormField label="Effective to" optional error={errors.to}>
          {(p) => <Input {...p} type="date" value={f.to} onChange={set("to")} />}
        </FormField>
      </div>
      <FormField label="Reason for this version" error={errors.reason}>
        {(p) => <Textarea {...p} rows={2} maxLength={500} value={f.reason} onChange={set("reason")} />}
      </FormField>
      <ActionError failure={failure} forbidden="You do not have permission to manage School branding." />
    </FormDialog>
  );
}

function ActivateDialog({ profile, onClose, onDone }: { profile: SchoolBrandingProfile; onClose: () => void; onDone: (message: string) => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [replace, setReplace] = useState(false);
  const { pending, failure, run } = useAction();
  async function submit() {
    const r = await run(() => activateSchoolBrandingProfile(orgId, schoolId, profile.id, { expected_row_version: profile.row_version, replace_active: replace }));
    if (r?.ok) onDone(`Version ${r.data.version_number} activated. It applies from ${dayLabel(r.data.effective_from)}.`);
  }
  return (
    <FormDialog title={`Activate version ${profile.version_number}`} submitLabel="Activate" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <Notice>
        This version applies {period(profile)}. An activated version is never edited afterwards. A version with a future
        start date is scheduled and does not apply before then.
      </Notice>
      <Checkbox
        checked={replace}
        onChange={(e) => setReplace(e.target.checked)}
        hint="Needed when this period overlaps the School’s current version. Without it, an overlap is refused and nothing changes."
      >
        End the current version when this one starts
      </Checkbox>
      <ActionError failure={failure} forbidden="You do not have permission to manage School branding." />
    </FormDialog>
  );
}

function RetireDialog({ profile, onClose, onDone }: { profile: SchoolBrandingProfile; onClose: () => void; onDone: (message: string) => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const { pending, failure, run } = useAction();
  async function submit() {
    const r = await run(() => retireSchoolBrandingProfile(orgId, schoolId, profile.id, { expected_row_version: profile.row_version }));
    if (r?.ok) onDone(`Version ${r.data.version_number} retired. The record is kept in the history.`);
  }
  return (
    <FormDialog title={`Retire version ${profile.version_number}`} submitLabel="Retire" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Only a draft or a version that has not started yet can be retired. A version that has taken effect is ended by
        activating a replacement. The version is kept in the history; nothing is deleted.
      </p>
      <p className="text-sm font-medium text-heading">{`Version ${profile.version_number}: ${profile.profile_name}, ${period(profile)}`}</p>
      <ActionError failure={failure} forbidden="You do not have permission to manage School branding." />
    </FormDialog>
  );
}

type Signatory = { name: string; designation: string; appointment_id?: number };
type Eligible = { appointment_id: number; name: string; designation: string; committee: string };
const MAX_SIGNATORIES = 6;

/**
 * Every appointment of this School that is recorded active and in tenure today, read from the committee
 * register. The server accepts only an active appointment of a committee of this School; a reference
 * confers no application permission.
 */
async function loadEligible(orgId: number, schoolId: number): Promise<ApiResult<Eligible[]>> {
  const bodies = await listCommittees(orgId, schoolId, "ACTIVE");
  if (!bodies.ok) return bodies;
  const people = await listCommitteePeople(orgId, schoolId);
  if (!people.ok) return people;
  const names = new Map(people.data.items.map((p) => [p.id, p.full_name]));
  const today = todayAtInstitution();
  const out: Eligible[] = [];
  for (const body of bodies.data.items) {
    const appointments = await listCommitteeAppointments(orgId, schoolId, body.id, "ACTIVE");
    if (!appointments.ok) return appointments;
    for (const a of appointments.data.items) {
      if (a.status !== "ACTIVE" || a.effective_from > today || (a.effective_to && a.effective_to < today)) continue;
      out.push({ appointment_id: a.id, name: names.get(a.person_id) ?? `Person ${a.person_id}`, designation: a.designation, committee: body.name });
    }
  }
  return { ok: true, data: out };
}

/** Authorized signatory references of one branding version: chosen from committee appointments, or typed. */
function SignatoryEditor({ value, onChange }: { value: Signatory[]; onChange: (next: Signatory[]) => void }) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const viewCommittees = can("committee.view");
  const eligible = useResource<Eligible[]>(
    async () => (viewCommittees ? loadEligible(orgId, schoolId) : { ok: true as const, data: [] }),
    `signatory-appointments-${orgId}-${schoolId}-${viewCommittees}`,
  );
  const [choice, setChoice] = useState("");
  const [name, setName] = useState("");
  const [designation, setDesignation] = useState("");
  const [error, setError] = useState<string>();
  const options = (eligible.resource.state === "ready" ? eligible.resource.data : []).filter(
    (e) => !value.some((v) => v.appointment_id === e.appointment_id),
  );
  const full = value.length >= MAX_SIGNATORIES;

  function addFromAppointment() {
    const picked = options.find((o) => String(o.appointment_id) === choice);
    if (!picked) return setError("Choose an appointment.");
    setError(undefined);
    onChange([...value, { name: picked.name, designation: picked.designation, appointment_id: picked.appointment_id }]);
    setChoice("");
  }
  function addTyped() {
    if (!name.trim() || !designation.trim()) return setError("Enter both a name and a designation.");
    setError(undefined);
    onChange([...value, { name: name.trim(), designation: designation.trim() }]);
    setName("");
    setDesignation("");
  }

  return (
    <fieldset className="space-y-3 rounded-control border border-line p-3">
      <legend className="px-1 text-sm font-medium text-heading">Authorized signatories</legend>
      <p className="text-xs text-secondary">
        Named on official documents of this version. Choosing a committee appointment records the reference; it confers no
        application permission and does not change the committee. At most {MAX_SIGNATORIES}. This version keeps them as
        recorded even if the appointment later ends.
      </p>
      {value.length === 0 ? (
        <p className="text-sm text-secondary">No signatory is named in this version.</p>
      ) : (
        <ul className="space-y-1 text-sm" aria-label="Signatories of this version">
          {value.map((s, i) => (
            <li key={`${s.appointment_id ?? "typed"}-${i}`} className="flex flex-wrap items-center justify-between gap-2">
              <span>
                <span className="font-medium text-heading">{s.name}</span>, {s.designation}
                {s.appointment_id ? <span className="text-secondary"> (committee appointment)</span> : null}
              </span>
              <Button onClick={() => onChange(value.filter((_, j) => j !== i))} aria-label={`Remove signatory ${s.name}, ${s.designation}`}>Remove</Button>
            </li>
          ))}
        </ul>
      )}
      {!full && (
        <>
          {viewCommittees ? (
            <div className="flex flex-wrap items-end gap-2">
              <div className="min-w-0 flex-1">
                <FormField label="Add from committee appointments" optional>
                  {(p) => (
                    <Select {...p} value={choice} onChange={(e) => setChoice(e.target.value)}>
                      <option value="">{eligible.resource.state === "loading" ? "Loading…" : options.length ? "Choose an appointment" : "No current appointment available"}</option>
                      {options.map((o) => (
                        <option key={o.appointment_id} value={o.appointment_id}>{`${o.name}, ${o.designation} (${o.committee})`}</option>
                      ))}
                    </Select>
                  )}
                </FormField>
              </div>
              <Button onClick={addFromAppointment} disabled={!choice}>Add signatory from appointment</Button>
            </div>
          ) : (
            <Notice>Choosing from committee appointments needs the committee viewing permission. A name and designation can still be typed.</Notice>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField label="Signatory name" optional>
              {(p) => <Input {...p} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
            </FormField>
            <FormField label="Signatory designation" optional>
              {(p) => <Input {...p} maxLength={120} value={designation} onChange={(e) => setDesignation(e.target.value)} />}
            </FormField>
          </div>
          <div><Button onClick={addTyped}>Add typed signatory</Button></div>
        </>
      )}
      {full && <Notice>The limit of {MAX_SIGNATORIES} signatories is reached.</Notice>}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </fieldset>
  );
}
