"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  DataTable,
  DetailList,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  Textarea,
  linkClass,
} from "@/design-system";
import { listAppointments, listBodies, listGovMembers } from "@/lib/api/governance-register";
import { getLegalOverview } from "@/lib/api/legal-entity";
import type { Organization } from "@/lib/api/organizations";
import {
  downloadDocument,
  getDocument,
  linkDocument,
  recordRenewal,
  retireDocument,
  updateDocument,
  uploadVersion,
  type DocOptions,
  type DocumentDetail,
  type DocumentLink,
  type DocumentVersion,
  type TrustDocument,
} from "@/lib/api/trust-documents";
import { useResource } from "@/lib/use-resource";

import {
  categoryLabel,
  FileBadge,
  formatBytes,
  saveFile,
  ScanBadge,
  scanNote,
  UploadRules,
  ValidityBadge,
} from "./document-common";
import { dayLabel, humanize, todayIn, VERIFICATION_LABELS } from "./legal-common";

type Dialog = "edit" | "upload" | "renew" | "retire" | "link" | null;

export function TrustDocumentDetail({
  trust,
  documentId,
  options,
  canManage,
  canDownload,
  onBack,
}: {
  trust: Organization;
  documentId: number;
  options: DocOptions;
  canManage: boolean;
  canDownload: boolean;
  onBack: () => void;
}) {
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const res = useResource(() => getDocument(trust.id, documentId), `doc-${trust.id}-${documentId}`);
  const download = useAction();

  async function changed(message: string) {
    setDialog(null);
    setNotice(message);
    await res.reload();
  }

  async function fetchFile(versionId?: number) {
    const result = await download.run(() => downloadDocument(trust.id, documentId, versionId));
    if (result?.ok) {
      saveFile(result.data.blob, result.data.filename);
      setNotice("Download started.");
    }
  }

  return (
    <div className="space-y-4">
      <Button onClick={onBack}>Back to documents</Button>
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={res.resource} onRetry={res.retry} label="Loading document">
        {(detail) => {
          const doc = detail.document;
          const retired = doc.status !== "ACTIVE";
          const close = () => setDialog(null);
          const stale = () => void res.reload();
          return (
            <div className="space-y-5">
              <Section
                title={doc.title}
                actions={
                  canManage && !retired ? (
                    <span className="flex flex-wrap gap-2">
                      <Button onClick={() => setDialog("edit")}>Edit details</Button>
                      <Button onClick={() => setDialog("upload")}>{doc.has_file ? "Replace file" : "Attach file"}</Button>
                      <Button onClick={() => setDialog("renew")}>Record renewal</Button>
                      <Button onClick={() => setDialog("retire")}>Retire</Button>
                    </span>
                  ) : undefined
                }
              >
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center gap-2" aria-label="Document states">
                    <ValidityBadge state={doc.renewal_state} />
                    {retired && doc.renewal_state !== "RETIRED" && <Badge tone="grey">Retired</Badge>}
                    <FileBadge hasFile={doc.has_file} version={doc.current_version_number} />
                    <Badge tone="grey">{`Verification: ${VERIFICATION_LABELS[doc.verification_status] ?? humanize(doc.verification_status)}`}</Badge>
                  </div>
                  <p className="text-xs text-secondary">
                    Validity comes from the dates. The file’s security scan and the institution’s own verification are
                    separate. Verification here is the institution’s record, not a government check.
                  </p>
                  {retired && <Notice>This document is retired. Its history is kept and can still be viewed.</Notice>}
                  <DetailList
                    items={[
                      ["Category", categoryLabel(doc.category, doc.category_label) ],
                      ["Reference", doc.reference_number ],
                      ["Issuing authority", doc.issuing_authority ],
                      ["Issue date", dayLabel(doc.issue_date) ],
                      ["Effective from", dayLabel(doc.effective_from) ],
                      ["Expiry date", doc.expiry_date ? dayLabel(doc.expiry_date) : "No expiry date" ],
                      ["Renewal due", dayLabel(doc.renewal_due_on) ],
                      ["Reminder", doc.renewal_reminder_days != null ? `${doc.renewal_reminder_days} days before` : ""],
                      ["Description", doc.description ],
                      ["Conditions", doc.conditions_text ],
                    ]}
                  />
                </div>
              </Section>

              <VersionsSection detail={detail} canDownload={canDownload} download={download} onDownload={fetchFile} />
              <HistorySection detail={detail} />
              <LinksSection trust={trust} detail={detail} canManage={canManage && !retired} onAdd={() => setDialog("link")} />

              {dialog === "edit" && (
                <EditDialog trust={trust} doc={doc} onClose={close} onDone={() => changed("Document details saved.")} onStale={stale} />
              )}
              {dialog === "upload" && (
                <UploadDialog trust={trust} doc={doc} options={options} onClose={close} onDone={(m) => changed(m)} onStale={stale} />
              )}
              {dialog === "renew" && (
                <RenewDialog
                  trust={trust}
                  doc={doc}
                  options={options}
                  onClose={close}
                  onDone={() => changed("Renewal recorded. The earlier details are kept in the history.")}
                  onStale={stale}
                />
              )}
              {dialog === "retire" && (
                <RetireDialog trust={trust} doc={doc} onClose={close} onDone={() => changed("Document retired. Its history is kept.")} onStale={stale} />
              )}
              {dialog === "link" && (
                <LinkDialog
                  trust={trust}
                  doc={doc}
                  options={options}
                  versions={detail.versions}
                  onClose={close}
                  onDone={() => changed("Related record linked.")}
                />
              )}
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}

function VersionsSection({
  detail,
  canDownload,
  download,
  onDownload,
}: {
  detail: DocumentDetail;
  canDownload: boolean;
  download: ReturnType<typeof useAction>;
  onDownload: (versionId?: number) => Promise<void>;
}) {
  const versions = [...detail.versions].sort((a, b) => b.version_number - a.version_number);
  const current = detail.document.current_version_id;
  return (
    <Section title="File and versions">
      <div className="space-y-3">
        {!canDownload && (
          <Notice>
            You can see this document’s details but not download its files. Downloading needs a separate permission.
          </Notice>
        )}
        <ActionError failure={download.failure} forbidden="You do not have permission to download this file." />
        {versions.length === 0 ? (
          <EmptyState title="No file attached">
            This is a metadata-only record. That is valid; a file can be attached later.
          </EmptyState>
        ) : (
          <DataTable
            label="Document versions"
            rows={versions}
            rowKey={(v) => v.id}
            columns={[
              {
                header: "Version",
                cell: (v) => (
                  <span className="text-left">
                    Version {v.version_number} {v.id === current && <Badge tone="green">Current</Badge>}
                  </span>
                ),
              },
              {
                header: "File",
                cell: (v) => (
                  <span className="text-left">
                    {v.display_filename}
                    <span className="block text-xs text-secondary">
                      {v.media_type} · {formatBytes(v.file_size_bytes)}
                    </span>
                  </span>
                ),
              },
              { header: "Uploaded", nowrap: true, cell: (v) => dayLabel(v.created_at) },
              { header: "Reason", cell: (v) => v.change_reason },
              {
                header: "Security check",
                cell: (v) => (
                  <span className="text-left">
                    <ScanBadge state={v.scan_status} />
                    <span className="block max-w-xs text-xs text-secondary">{scanNote(v.scan_status)}</span>
                  </span>
                ),
              },
              {
                header: "Actions",
                align: "right",
                cell: (v: DocumentVersion) =>
                  canDownload ? (
                    <Button
                      disabled={download.pending}
                      onClick={() => void onDownload(v.id === current ? undefined : v.id)}
                      aria-label={`Download version ${v.version_number}`}
                    >
                      {download.pending ? "Downloading…" : "Download"}
                    </Button>
                  ) : (
                    <span className="text-xs text-secondary">Download not permitted</span>
                  ),
              },
            ]}
          />
        )}
      </div>
    </Section>
  );
}

function HistorySection({ detail }: { detail: DocumentDetail }) {
  const rows = [...detail.history].sort((a, b) => b.entry_no - a.entry_no);
  return (
    <Section title="Validity and renewal history">
      {rows.length === 0 ? (
        <EmptyState title="No renewals or corrections">
          Changes to the reference or validity dates are listed here and cannot be edited.
        </EmptyState>
      ) : (
        <DataTable
          label="Validity and renewal history"
          rows={rows}
          rowKey={(h) => h.id}
          columns={[
            { header: "Entry", cell: (h) => <span>#{h.entry_no} · {humanize(h.entry_kind)}</span> },
            { header: "Recorded", nowrap: true, cell: (h) => dayLabel(h.recorded_on) },
            { header: "Renewed on", nowrap: true, cell: (h) => dayLabel(h.renewed_on) },
            { header: "Reason", cell: (h) => h.reason },
            {
              header: "Expiry",
              cell: (h) => (
                <span className="text-left">
                  {h.previous_expiry_date ? dayLabel(h.previous_expiry_date) : "none"} →{" "}
                  {h.new_expiry_date ? dayLabel(h.new_expiry_date) : "none"}
                </span>
              ),
            },
            {
              header: "Reference",
              cell: (h) => (
                <span className="text-left">
                  {h.previous_reference_number ?? "none"} → {h.new_reference_number ?? "none"}
                  {h.renewal_reference && (
                    <span className="block text-xs text-secondary">Renewal ref. {h.renewal_reference}</span>
                  )}
                </span>
              ),
            },
            {
              header: "File",
              cell: (h) => (h.new_version_id ? "New version attached" : <span className="text-secondary">No new file</span>),
            },
          ]}
        />
      )}
    </Section>
  );
}

const KIND_LABELS: Record<string, string> = {
  LEGAL_PROFILE: "Legal entity profile",
  GOVERNING_BODY: "Governing body",
  GOVERNANCE_MEMBER: "Governance member",
  INSTITUTIONAL_APPOINTMENT: "Appointment",
};

function LinksSection({
  trust,
  detail,
  canManage,
  onAdd,
}: {
  trust: Organization;
  detail: DocumentDetail;
  canManage: boolean;
  onAdd: () => void;
}) {
  // Names come from the governance register; where the person may not see it, the record
  // is shown by its number only.
  const names = useResource(async () => {
    const [bodies, members, appts] = await Promise.all([
      listBodies(trust.id),
      listGovMembers(trust.id),
      listAppointments(trust.id, {}),
    ]);
    const map = new Map<string, string>();
    if (bodies.ok) bodies.data.items.forEach((b) => map.set(`GOVERNING_BODY:${b.id}`, b.name));
    if (members.ok) members.data.items.forEach((m) => map.set(`GOVERNANCE_MEMBER:${m.id}`, m.full_name));
    if (appts.ok) {
      appts.data.items.forEach((a) => {
        const who = members.ok ? members.data.items.find((m) => m.id === a.person_id)?.full_name : undefined;
        map.set(`INSTITUTIONAL_APPOINTMENT:${a.id}`, `${a.designation}${who ? ` — ${who}` : ""}`);
      });
    }
    return { ok: true as const, data: map };
  }, `doc-link-names-${trust.id}-${detail.links.length}`);
  const map = names.resource.state === "ready" ? names.resource.data : new Map<string, string>();

  const targetOf = (l: DocumentLink) =>
    l.resource_kind === "LEGAL_PROFILE"
      ? l.legal_profile_id
      : l.resource_kind === "GOVERNING_BODY"
        ? l.body_id
        : l.resource_kind === "GOVERNANCE_MEMBER"
          ? l.person_id
          : l.appointment_id;

  return (
    <Section title="Related institutional records" actions={canManage ? <Button onClick={onAdd}>Link a record</Button> : undefined}>
      {detail.links.length === 0 ? (
        <EmptyState title="No related records">
          Link this document to the legal entity profile or a governance record. Linking never changes that record.
        </EmptyState>
      ) : (
        <DataTable
          label="Related records"
          rows={detail.links}
          rowKey={(l) => l.id}
          columns={[
            { header: "Record type", cell: (l) => KIND_LABELS[l.resource_kind] ?? humanize(l.resource_kind) },
            {
              header: "Record",
              cell: (l) =>
                l.resource_kind === "LEGAL_PROFILE"
                  ? `Profile revision #${targetOf(l)}`
                  : (map.get(`${l.resource_kind}:${targetOf(l)}`) ?? `#${targetOf(l)}`),
            },
            { header: "Role", cell: (l) => humanize(l.link_role) },
            { header: "File", cell: (l) => (l.document_version_id ? "A specific version" : "Whole document") },
            {
              header: "Open",
              align: "right",
              cell: (l) => (
                <Link
                  className={linkClass}
                  href={`/trusts/${trust.id}/${l.resource_kind === "LEGAL_PROFILE" ? "legal-entity" : "governance-register"}`}
                >
                  Open register
                </Link>
              ),
            },
          ]}
        />
      )}
    </Section>
  );
}

type DialogProps = { trust: Organization; doc: TrustDocument; onClose: () => void; onStale: () => void };

function EditDialog({ trust, doc, onClose, onDone, onStale }: DialogProps & { onDone: () => void }) {
  const [f, setF] = useState({
    title: doc.title,
    reference: doc.reference_number ?? "",
    authority: doc.issuing_authority ?? "",
    issue: doc.issue_date ?? "",
    effective: doc.effective_from ?? "",
    expiry: doc.expiry_date ?? "",
    renewal: doc.renewal_due_on ?? "",
    reminder: doc.renewal_reminder_days != null ? String(doc.renewal_reminder_days) : "",
    description: doc.description ?? "",
    conditions: doc.conditions_text ?? "",
    reason: "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const validityChanged =
    f.reference.trim() !== (doc.reference_number ?? "") ||
    f.issue !== (doc.issue_date ?? "") ||
    f.effective !== (doc.effective_from ?? "") ||
    f.expiry !== (doc.expiry_date ?? "") ||
    f.renewal !== (doc.renewal_due_on ?? "");

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.title.trim()) p.title = "Enter the document title.";
    if (f.issue && f.expiry && f.expiry < f.issue) p.expiry = "The expiry date cannot be before the issue date.";
    if (validityChanged && !f.reason.trim()) p.reason = "Say why the reference or a date is being corrected.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const t = (v: string) => v.trim() || null;
    const body: Parameters<typeof updateDocument>[2] = { expected_row_version: doc.row_version };
    if (f.title.trim() !== doc.title) body.title = f.title.trim();
    if (f.reference.trim() !== (doc.reference_number ?? "")) body.reference_number = t(f.reference);
    if (f.authority.trim() !== (doc.issuing_authority ?? "")) body.issuing_authority = t(f.authority);
    if (f.issue !== (doc.issue_date ?? "")) body.issue_date = f.issue || null;
    if (f.effective !== (doc.effective_from ?? "")) body.effective_from = f.effective || null;
    if (f.expiry !== (doc.expiry_date ?? "")) body.expiry_date = f.expiry || null;
    if (f.renewal !== (doc.renewal_due_on ?? "")) body.renewal_due_on = f.renewal || null;
    if (f.reminder !== (doc.renewal_reminder_days != null ? String(doc.renewal_reminder_days) : ""))
      body.renewal_reminder_days = f.reminder ? Number(f.reminder) : null;
    if (f.description.trim() !== (doc.description ?? "")) body.description = t(f.description);
    if (f.conditions.trim() !== (doc.conditions_text ?? "")) body.conditions_text = t(f.conditions);
    if (validityChanged) body.change_reason = f.reason.trim();
    const result = await run(() => updateDocument(trust.id, doc.id, body));
    if (result?.ok) onDone();
    else if (result?.kind === "conflict") onStale();
  }

  return (
    <FormDialog title="Edit document details" submitLabel="Save changes" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden="You do not have permission to change documents." onReload={onStale} />
      <FormField label="Title" error={errors.title}>
        {(props) => <Input {...props} maxLength={200} value={f.title} onChange={set("title")} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Reference number" optional>{(props) => <Input {...props} maxLength={120} value={f.reference} onChange={set("reference")} />}</FormField>
        <FormField label="Issuing authority" optional>{(props) => <Input {...props} maxLength={200} value={f.authority} onChange={set("authority")} />}</FormField>
        <FormField label="Issue date" optional>{(props) => <Input {...props} type="date" value={f.issue} onChange={set("issue")} />}</FormField>
        <FormField label="Effective from" optional>{(props) => <Input {...props} type="date" value={f.effective} onChange={set("effective")} />}</FormField>
        <FormField label="Expiry date" optional error={errors.expiry}>{(props) => <Input {...props} type="date" value={f.expiry} onChange={set("expiry")} />}</FormField>
        <FormField label="Renewal due on" optional>{(props) => <Input {...props} type="date" value={f.renewal} onChange={set("renewal")} />}</FormField>
        <FormField label="Renewal reminder (days before)" optional>{(props) => <Input {...props} inputMode="numeric" value={f.reminder} onChange={set("reminder")} />}</FormField>
      </div>
      <FormField label="Description" optional>{(props) => <Textarea {...props} rows={2} maxLength={500} value={f.description} onChange={set("description")} />}</FormField>
      <FormField label="Conditions" optional>{(props) => <Textarea {...props} rows={2} maxLength={500} value={f.conditions} onChange={set("conditions")} />}</FormField>
      {validityChanged && (
        <FormField label="Reason for the correction" error={errors.reason} hint="Kept in the validity history. For a renewal, use Record renewal instead.">
          {(props) => <Textarea {...props} rows={2} maxLength={300} value={f.reason} onChange={set("reason")} />}
        </FormField>
      )}
    </FormDialog>
  );
}

function UploadDialog({
  trust,
  doc,
  options,
  onClose,
  onDone,
  onStale,
}: DialogProps & { options: DocOptions; onDone: (message: string) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const replacing = doc.has_file;

  async function submit() {
    const p: Record<string, string> = {};
    if (!file) p.file = "Choose a file.";
    else if (file.size > options.max_upload_bytes) p.file = `This file is larger than the ${formatBytes(options.max_upload_bytes)} limit.`;
    else if (file.size === 0) p.file = "This file is empty.";
    if (!reason.trim()) p.reason = "Say why the file is being attached or replaced.";
    setErrors(p);
    if (Object.keys(p).length || !file) return;
    const result = await run(() =>
      uploadVersion(trust.id, doc.id, { file, change_reason: reason.trim(), expected_row_version: doc.row_version }),
    );
    if (result?.ok) onDone(replacing ? "New version uploaded. The earlier versions are kept." : "File attached as version 1.");
    else if (result?.kind === "conflict") onStale();
  }

  return (
    <FormDialog
      title={replacing ? "Replace file" : "Attach file"}
      submitLabel={replacing ? "Upload new version" : "Upload file"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        {replacing
          ? `This becomes version ${doc.current_version_number + 1}. Version ${doc.current_version_number} and earlier are kept and are not changed.`
          : "The file becomes version 1 of this document."}
      </p>
      <UploadRules options={options} />
      <ActionError failure={failure} forbidden="You do not have permission to upload files." onReload={onStale} />
      {pending && <Notice>Uploading. Please keep this window open.</Notice>}
      <FormField label="File" error={errors.file}>
        {(props) => (
          <Input
            {...props}
            type="file"
            accept={options.allowed_media_types.join(",")}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        )}
      </FormField>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
    </FormDialog>
  );
}

function RenewDialog({
  trust,
  doc,
  options,
  onClose,
  onDone,
  onStale,
}: DialogProps & { options: DocOptions; onDone: () => void }) {
  const today = todayIn(trust.timezone);
  const [f, setF] = useState({ renewedOn: today, reason: "", renewalRef: "", reference: "", issue: "", effective: "", expiry: "", due: "" });
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.renewedOn) p.renewedOn = "Enter the renewal date.";
    else if (f.renewedOn > today) p.renewedOn = "The renewal date cannot be in the future.";
    if (!f.reason.trim()) p.reason = "Say why this is being renewed.";
    if (f.expiry && doc.expiry_date && f.expiry <= doc.expiry_date) p.expiry = "The new expiry date must be later than the current one.";
    if (file && file.size > options.max_upload_bytes) p.file = `This file is larger than the ${formatBytes(options.max_upload_bytes)} limit.`;
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      recordRenewal(trust.id, doc.id, {
        renewed_on: f.renewedOn,
        reason: f.reason.trim(),
        expected_row_version: doc.row_version,
        renewal_reference: f.renewalRef.trim(),
        reference_number: f.reference.trim(),
        issue_date: f.issue,
        effective_from: f.effective,
        expiry_date: f.expiry,
        renewal_due_on: f.due,
        file,
      }),
    );
    if (result?.ok) onDone();
    else if (result?.kind === "conflict") onStale();
  }

  return (
    <FormDialog title="Record renewal" submitLabel="Record renewal" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The current details are kept in the history. Leave a field blank to keep its current value.
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to record renewals." onReload={onStale} />
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Renewed on" error={errors.renewedOn}>{(props) => <Input {...props} type="date" max={today} value={f.renewedOn} onChange={set("renewedOn")} />}</FormField>
        <FormField label="Renewal reference" optional>{(props) => <Input {...props} maxLength={120} value={f.renewalRef} onChange={set("renewalRef")} />}</FormField>
        <FormField label="New reference number" optional>{(props) => <Input {...props} maxLength={120} value={f.reference} onChange={set("reference")} />}</FormField>
        <FormField label="New issue date" optional>{(props) => <Input {...props} type="date" value={f.issue} onChange={set("issue")} />}</FormField>
        <FormField label="New effective from" optional>{(props) => <Input {...props} type="date" value={f.effective} onChange={set("effective")} />}</FormField>
        <FormField label="New expiry date" optional error={errors.expiry}>{(props) => <Input {...props} type="date" value={f.expiry} onChange={set("expiry")} />}</FormField>
        <FormField label="Next renewal due" optional>{(props) => <Input {...props} type="date" value={f.due} onChange={set("due")} />}</FormField>
      </div>
      <FormField label="Reason" error={errors.reason}>{(props) => <Textarea {...props} rows={2} maxLength={300} value={f.reason} onChange={set("reason")} />}</FormField>
      <UploadRules options={options} />
      <FormField label="Renewed document file" optional error={errors.file}>
        {(props) => <Input {...props} type="file" accept={options.allowed_media_types.join(",")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
      </FormField>
    </FormDialog>
  );
}

function RetireDialog({ trust, doc, onClose, onDone, onStale }: DialogProps & { onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!reason.trim()) return setError("Say why this document is being retired.");
    setError("");
    const result = await run(() =>
      retireDocument(trust.id, doc.id, { expected_row_version: doc.row_version, change_reason: reason.trim() }),
    );
    if (result?.ok) onDone();
    else if (result?.kind === "conflict") onStale();
  }

  return (
    <FormDialog title="Retire document" submitLabel="Retire document" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Retiring removes “{doc.title}” from the active register. Nothing is deleted: its details, files, versions and
        history stay available and can still be viewed. A retired document cannot be edited.
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to retire documents." onReload={onStale} />
      <FormField label="Reason" error={error}>
        {(props) => <Textarea {...props} rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
    </FormDialog>
  );
}

type Target = { id: number; label: string };

function LinkDialog({
  trust,
  doc,
  options,
  versions,
  onClose,
  onDone,
}: {
  trust: Organization;
  doc: TrustDocument;
  options: DocOptions;
  versions: DocumentVersion[];
  onClose: () => void;
  onDone: () => void;
}) {
  const [kind, setKind] = useState(options.link_kinds[0] ?? "LEGAL_PROFILE");
  const [target, setTarget] = useState("");
  const [role, setRole] = useState(options.link_roles[0] ?? "");
  const [version, setVersion] = useState("");
  const [error, setError] = useState("");
  const { pending, failure, run } = useAction();
  // Only records of this Trust are offered; the server refuses anything else.
  const targets = useResource(async () => {
    if (kind === "LEGAL_PROFILE") {
      const r = await getLegalOverview(trust.id);
      if (!r.ok) return r;
      const rows: Target[] = r.data.current ? [{ id: r.data.current.id, label: `${r.data.current.legal_name} (current profile)` }] : [];
      return { ok: true as const, data: rows };
    }
    if (kind === "GOVERNING_BODY") {
      const r = await listBodies(trust.id);
      if (!r.ok) return r;
      return { ok: true as const, data: r.data.items.map((b): Target => ({ id: b.id, label: b.name })) };
    }
    if (kind === "GOVERNANCE_MEMBER") {
      const r = await listGovMembers(trust.id);
      if (!r.ok) return r;
      return { ok: true as const, data: r.data.items.map((m): Target => ({ id: m.id, label: m.full_name })) };
    }
    const [a, m] = await Promise.all([listAppointments(trust.id, {}), listGovMembers(trust.id)]);
    if (!a.ok) return a;
    const people = m.ok ? m.data.items : [];
    return {
      ok: true as const,
      data: a.data.items.map(
        (x): Target => ({ id: x.id, label: `${x.designation} — ${people.find((p) => p.id === x.person_id)?.full_name ?? `#${x.person_id}`}` }),
      ),
    };
  }, `doc-link-targets-${trust.id}-${kind}`);

  async function submit() {
    if (!target) return setError("Choose the record to link.");
    setError("");
    const result = await run(() =>
      linkDocument(trust.id, doc.id, {
        resource_kind: kind,
        target_id: Number(target),
        link_role: role || undefined,
        document_version_id: version ? Number(version) : null,
      }),
    );
    if (result?.ok) onDone();
  }

  const list = targets.resource.state === "ready" ? targets.resource.data : [];
  return (
    <FormDialog title="Link a related record" submitLabel="Link record" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">Linking only associates the document. It never changes the legal entity or governance record.</p>
      <ActionError failure={failure} forbidden="You do not have permission to link records." />
      <FormField label="Record type">
        {(props) => (
          <Select
            {...props}
            value={kind}
            onChange={(e) => {
              setKind(e.target.value);
              setTarget("");
            }}
          >
            {options.link_kinds.map((k) => (
              <option key={k} value={k}>{KIND_LABELS[k] ?? humanize(k)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Record" error={error}>
        {(props) => (
          <Select {...props} value={target} onChange={(e) => setTarget(e.target.value)} disabled={targets.resource.state !== "ready"}>
            <option value="">{targets.resource.state === "loading" ? "Loading…" : "Choose a record"}</option>
            {list.map((t) => (
              <option key={t.id} value={t.id}>{t.label}</option>
            ))}
          </Select>
        )}
      </FormField>
      {targets.resource.state === "failed" && <Notice tone="error">These records cannot be listed with your access.</Notice>}
      {targets.resource.state === "ready" && list.length === 0 && <Notice>No records of this type exist yet.</Notice>}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Role" optional>
          {(props) => (
            <Select {...props} value={role} onChange={(e) => setRole(e.target.value)}>
              {options.link_roles.map((r) => (
                <option key={r} value={r}>{humanize(r)}</option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="File version" optional>
          {(props) => (
            <Select {...props} value={version} onChange={(e) => setVersion(e.target.value)}>
              <option value="">Whole document</option>
              {versions.map((v) => (
                <option key={v.id} value={v.id}>Version {v.version_number}</option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
    </FormDialog>
  );
}
