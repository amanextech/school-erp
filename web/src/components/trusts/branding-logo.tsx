"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, DetailList, Dialog, EmptyState, FormField, Input, Notice, Section, Select, Textarea } from "@/design-system";
import { pageSchools } from "@/lib/api/organizations";
import {
  downloadLogo,
  downloadSchoolEffectiveLogo,
  getSchoolEffectiveBranding,
  uploadLogo,
  type LogoVersion,
  type SchoolEffectiveBranding,
} from "@/lib/api/trust-branding";
import { useResource } from "@/lib/use-resource";

import { LOGO_MAX_BYTES, LOGO_RULES, LOGO_TYPES, LogoPreview, formatSize, typeName } from "./branding-common";
import { ScanBadge } from "./document-common";
import { dayLabel } from "./legal-common";

/** The logo in effect, the upload form and every logo version. */
export function LogoSection({
  trustId, canManage, logos, version, onUploaded,
}: {
  trustId: number;
  canManage: boolean;
  logos: LogoVersion[];
  version: number;
  onUploaded: (message: string) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [inputKey, setInputKey] = useState(0);
  const [preview, setPreview] = useState<LogoVersion | null>(null);
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!file) p.file = "Choose a PNG or JPEG file.";
    else if (!(LOGO_TYPES as readonly string[]).includes(file.type)) p.file = "This file is not a PNG or JPEG image.";
    else if (file.size > LOGO_MAX_BYTES) p.file = "This file is larger than 5 MB.";
    else if (file.size === 0) p.file = "This file is empty.";
    if (!reason.trim()) p.reason = "Give the reason for this logo.";
    setErrors(p);
    if (Object.keys(p).length || !file) return;
    const r = await run(() => uploadLogo(trustId, { file, change_reason: reason.trim() }));
    if (r?.ok) {
      setFile(null);
      setReason("");
      setInputKey((k) => k + 1);
      onUploaded(
        `Logo version ${r.data.version_number} uploaded. It applies only after a branding version that uses it is activated.`,
      );
    }
  }

  return (
    <div className="space-y-5">
      <Section title="Logo in effect" description="The logo of the branding version in effect today.">
        <LogoPreview
          load={() => downloadLogo(trustId)}
          loadKey={`current-${trustId}-${version}`}
          alt="Trust logo in effect"
          empty="No logo is in effect. Upload a logo, then use it in a branding version."
        />
      </Section>

      {canManage && (
        <Section title="Upload a logo" description="A new upload is added as the next logo version; earlier logo versions are kept.">
          <form
            aria-label="Upload logo"
            noValidate
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            <p className="text-xs text-secondary">{LOGO_RULES}</p>
            <FormField label="Logo file" error={errors.file}>
              {(p) => (
                <Input
                  {...p}
                  key={inputKey}
                  type="file"
                  accept={LOGO_TYPES.join(",")}
                  disabled={pending}
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />
              )}
            </FormField>
            <FormField label="Reason for this logo" error={errors.reason}>
              {(p) => <Textarea {...p} rows={2} maxLength={500} disabled={pending} value={reason} onChange={(e) => setReason(e.target.value)} />}
            </FormField>
            <ActionError failure={failure} forbidden="You do not have permission to manage Trust branding." />
            <Button type="submit" variant="primary" disabled={pending}>{pending ? "Uploading…" : "Upload logo"}</Button>
          </form>
        </Section>
      )}

      <Section title="Logo versions" description="Every logo uploaded for this Trust. Logo versions are never deleted.">
        {logos.length === 0 ? (
          <EmptyState title="No logo uploaded yet">{canManage ? "Upload a PNG or JPEG logo above." : "No logo has been uploaded."}</EmptyState>
        ) : (
          <DataTable
            label="Logo versions"
            rows={logos}
            rowKey={(l) => l.version_id}
            columns={[
              { header: "Version", cell: (l) => `Logo version ${l.version_number}` },
              { header: "Type and size", cell: (l) => `${typeName(l.media_type)}, ${formatSize(l.file_size_bytes)}` },
              { header: "Uploaded", nowrap: true, cell: (l) => dayLabel(l.uploaded_at) },
              { header: "Reason", cell: (l) => l.change_reason ?? "" },
              { header: "Security check", cell: (l) => <ScanBadge state={l.scan_status} /> },
              { header: "Used by branding", cell: (l) => (l.used_by_branding ? <Badge tone="green">In a branding version</Badge> : <Badge tone="grey">Not used</Badge>) },
              {
                header: "Actions",
                align: "right",
                cell: (l) => <Button onClick={() => setPreview(l)} aria-label={`Preview logo version ${l.version_number}`}>Preview</Button>,
              },
            ]}
          />
        )}
      </Section>

      {preview && (
        <Dialog title={`Logo version ${preview.version_number}`} onClose={() => setPreview(null)}>
          <div className="space-y-4">
            <LogoPreview load={() => downloadLogo(trustId, preview.version_id)} loadKey={`v-${preview.version_id}`} alt={`Logo version ${preview.version_number}`} />
            <p className="text-sm text-secondary">{`${typeName(preview.media_type)}, ${formatSize(preview.file_size_bytes)}, uploaded ${dayLabel(preview.uploaded_at)}.`}</p>
            <div className="flex justify-end"><Button onClick={() => setPreview(null)}>Close</Button></div>
          </div>
        </Dialog>
      )}
    </div>
  );
}

const SOURCE: Record<string, { label: string; tone: "green" | "blue" | "grey" }> = {
  SCHOOL: { label: "School’s own", tone: "green" },
  TRUST: { label: "Trust fallback", tone: "blue" },
  NONE: { label: "Not set", tone: "grey" },
};

const FIELD_LABELS: [key: string, label: string][] = [
  ["logo", "Logo"],
  ["primary_color_hex", "Primary colour"],
  ["secondary_color_hex", "Secondary colour"],
  ["accent_color_hex", "Accent colour"],
  ["tagline", "Tagline"],
];

/**
 * Read-only check of how one School resolves its presentation branding: its own value first, then the Trust's.
 * The server decides each value and its source; the School's legal identity is shown beside it, unchanged.
 */
export function SchoolResolution({ trustId, version }: { trustId: number; version: number }) {
  const schools = useResource(() => pageSchools(trustId, 100, 0), `brand-schools-${trustId}`);
  const [schoolId, setSchoolId] = useState("");
  return (
    <Section
      title="How a School presents this branding"
      description="A School's own presentation branding comes first; the Trust's branding is only a fallback for the logo, colours and tagline. A School's legal name, address and contact details are never replaced."
    >
      <div className="space-y-4">
        <ResourceView resource={schools.resource} onRetry={schools.retry} label="Loading Schools">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No Schools">This Trust has no Schools yet.</EmptyState>
            ) : (
              <div className="max-w-sm">
                <FormField label="School">
                  {(p) => (
                    <Select {...p} value={schoolId} onChange={(e) => setSchoolId(e.target.value)}>
                      <option value="">Choose a School</option>
                      {page.items.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
                    </Select>
                  )}
                </FormField>
              </div>
            )
          }
        </ResourceView>
        {schoolId && <SchoolResult trustId={trustId} schoolId={Number(schoolId)} version={version} />}
      </div>
    </Section>
  );
}

function SchoolResult({ trustId, schoolId, version }: { trustId: number; schoolId: number; version: number }) {
  const r = useResource(() => getSchoolEffectiveBranding(trustId, schoolId), `brand-school-${trustId}-${schoolId}-${version}`);
  return (
    <ResourceView resource={r.resource} onRetry={r.retry} label="Resolving School branding">
      {(data) => <SchoolResultView trustId={trustId} schoolId={schoolId} data={data} version={version} />}
    </ResourceView>
  );
}

export function SchoolResultView({ trustId, schoolId, data, version }: { trustId: number; schoolId: number; data: SchoolEffectiveBranding; version: number }) {
  const id = data.identity;
  const text = (k: string) => (typeof id[k] === "string" ? (id[k] as string) : "");
  const address = Array.isArray(id.address) ? (id.address as string[]).join(", ") : "";
  return (
    <div className="grid gap-5 lg:grid-cols-2" aria-label="School branding resolution">
      <div className="space-y-3">
        <h3 className="text-sm font-semibold text-heading">Presentation branding that applies</h3>
        {data.values.logo ? (
          <LogoPreview load={() => downloadSchoolEffectiveLogo(trustId, schoolId)} loadKey={`school-${schoolId}-${version}-${data.as_of}`} alt="Logo that applies to this School" />
        ) : null}
        <ul className="space-y-1.5 text-sm">
          {FIELD_LABELS.map(([key, label]) => {
            const value = data.values[key];
            const shown = key === "logo" ? (value ? "Logo set" : "Not set") : typeof value === "string" && value ? value : "Not set";
            const source = SOURCE[data.sources[key] ?? "NONE"] ?? SOURCE.NONE;
            return (
              <li key={key} className="flex flex-wrap items-center justify-between gap-2">
                <span><span className="text-secondary">{label}: </span><span className="font-medium text-heading">{shown}</span></span>
                <Badge tone={source.tone}>{source.label}</Badge>
              </li>
            );
          })}
        </ul>
        <p className="text-xs text-secondary">{`As of ${dayLabel(data.as_of)}.`}</p>
      </div>
      <div className="space-y-3">
        <h3 className="text-sm font-semibold text-heading">School’s own legal identity (unchanged)</h3>
        <DetailList
          items={[
            ["Legal name", text("legal_name")],
            ["Display name", text("display_name")],
            ["Address", address],
            ["Telephone", text("telephone")],
            ["Email", text("email")],
          ]}
        />
        <Notice>These come from the School’s own records. Trust branding never supplies them.</Notice>
      </div>
    </div>
  );
}
