"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { saveFile } from "@/components/trusts/document-common";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  Textarea,
  type BadgeTone,
} from "@/design-system";
import {
  DOCUMENT_CATEGORIES,
  downloadDocument,
  getDocument,
  listDocuments,
  retireDocument,
  uploadDocument,
  uploadDocumentVersion,
  verifyDocument,
  type DocumentDetail,
  type DocumentVerification,
  type StudentDocument,
} from "@/lib/api/students";
import { formatDate, formatDateTime } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { PERM, useStudentScope } from "./common";
import type { SectionProps } from "./student-profile";

const ACCEPT = "application/pdf,image/png,image/jpeg,text/plain";
const categoryLabel = (code: string) => DOCUMENT_CATEGORIES.find(([value]) => value === code)?.[1] ?? code;
const VERIFICATION: Record<DocumentVerification, [BadgeTone, string]> = {
  INSTITUTION_PROVIDED: ["grey", "Provided by the school"],
  INTERNALLY_REVIEWED: ["blue", "Reviewed internally"],
  EXTERNALLY_VERIFIED: ["green", "Verified externally"],
};
const SCAN: Record<string, [BadgeTone, string]> = {
  CLEAN: ["green", "Scanned: clean"],
  UNSCANNED: ["amber", "Not scanned"],
  INFECTED: ["red", "Rejected by scan"],
};

type Dialog = "upload" | { kind: "version" | "verify" | "retire"; doc: StudentDocument } | null;

export function StudentDocuments({ student }: SectionProps) {
  const { trust, schoolId, can } = useStudentScope();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const { resource, reload, retry } = useResource(
    () => listDocuments(trust.id, schoolId, student.id),
    `student-documents-${trust.id}-${schoolId}-${student.id}`,
  );
  const live = student.record_status === "ACTIVE";
  const canManage = can(PERM.documentManage) && live;

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await reload();
  }

  return (
    <Section
      title="Documents"
      description="Files are stored privately and are only handed out through a protected download. Every version is kept."
      actions={canManage ? <Button onClick={() => setDialog("upload")}>Upload document</Button> : undefined}
    >
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={resource} onRetry={retry} label="Loading documents">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No documents">{canManage ? "Upload the student’s first document." : "No document is recorded for this student."}</EmptyState>
          ) : (
            <div className="space-y-4">
              <DataTable
                label="Student documents"
                rows={data.items}
                rowKey={(d) => d.id}
                columns={[
                  { header: "Title", cell: (d) => <span className="font-semibold text-heading">{d.title}</span> },
                  { header: "Category", cell: (d) => categoryLabel(d.category) },
                  {
                    header: "Status",
                    cell: (d) => (
                      <span className="flex flex-wrap gap-1">
                        <Badge tone={d.status === "ACTIVE" ? "green" : "grey"}>{d.status === "ACTIVE" ? "Active" : "Retired"}</Badge>
                        <Badge tone={VERIFICATION[d.verification_status]?.[0] ?? "grey"}>
                          {VERIFICATION[d.verification_status]?.[1] ?? d.verification_status}
                        </Badge>
                      </span>
                    ),
                  },
                  { header: "Version", cell: (d) => `v${d.current_version_number}`, nowrap: true },
                  {
                    header: "Action",
                    cell: (d) => (
                      <Button onClick={() => setOpen(open === d.id ? null : d.id)} aria-expanded={open === d.id}>
                        {open === d.id ? "Hide details" : "Details"}
                      </Button>
                    ),
                  },
                ]}
              />
              {open !== null && data.items.some((d) => d.id === open) && (
                <DocumentDetailPanel
                  student={student}
                  documentId={open}
                  live={live}
                  canManage={canManage}
                  onAction={(kind, doc) => setDialog({ kind, doc })}
                  refreshKey={data.items.map((d) => `${d.id}:${d.row_version}`).join(",")}
                />
              )}
            </div>
          )
        }
      </ResourceView>
      {dialog === "upload" && <UploadDialog student={student} onClose={() => setDialog(null)} onDone={() => void done("Document uploaded.")} />}
      {dialog && dialog !== "upload" && dialog.kind === "version" && (
        <VersionDialog student={student} doc={dialog.doc} onClose={() => setDialog(null)} onDone={() => void done("New version uploaded.")} onStale={() => void reload()} />
      )}
      {dialog && dialog !== "upload" && dialog.kind === "verify" && (
        <VerifyDialog student={student} doc={dialog.doc} onClose={() => setDialog(null)} onDone={() => void done("Verification recorded.")} onStale={() => void reload()} />
      )}
      {dialog && dialog !== "upload" && dialog.kind === "retire" && (
        <RetireDialog student={student} doc={dialog.doc} onClose={() => setDialog(null)} onDone={() => void done("Document retired.")} onStale={() => void reload()} />
      )}
    </Section>
  );
}

function DocumentDetailPanel({
  student,
  documentId,
  live,
  canManage,
  onAction,
  refreshKey,
}: {
  student: SectionProps["student"];
  documentId: number;
  live: boolean;
  canManage: boolean;
  onAction: (kind: "version" | "verify" | "retire", doc: StudentDocument) => void;
  refreshKey: string;
}) {
  const { trust, schoolId, can } = useStudentScope();
  const download = useAction();
  const [message, setMessage] = useState<string | null>(null);
  const { resource, retry } = useResource(
    () => getDocument(trust.id, schoolId, student.id, documentId),
    `student-document-${trust.id}-${schoolId}-${student.id}-${documentId}-${refreshKey}`,
  );
  const canDownload = can(PERM.documentDownload);
  const canVerify = can(PERM.documentVerify) && live;

  async function fetchFile(versionId: number) {
    setMessage(null);
    const result = await download.run(() => downloadDocument(trust.id, schoolId, student.id, documentId, versionId));
    if (result?.ok) {
      saveFile(result.data.blob, result.data.filename);
      setMessage("Download started.");
    }
  }

  return (
    <ResourceView resource={resource} onRetry={retry} label="Loading document">
      {(detail: DocumentDetail) => {
        const doc = detail.document;
        const active = doc.status === "ACTIVE";
        return (
          <div className="space-y-3 rounded-card border border-line bg-surface p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h3 className="font-semibold text-heading">{doc.title}</h3>
                <p className="text-sm text-secondary">
                  {categoryLabel(doc.category)}
                  {doc.verified_at ? ` · verified ${formatDate(doc.verified_at)}` : ""}
                </p>
              </div>
              <span className="flex flex-wrap gap-2">
                {canManage && active && <Button onClick={() => onAction("version", doc)}>Upload new version</Button>}
                {canVerify && active && <Button onClick={() => onAction("verify", doc)}>Record verification</Button>}
                {canManage && active && <Button onClick={() => onAction("retire", doc)}>Retire</Button>}
              </span>
            </div>
            {!canDownload && <Notice tone="info">You can see this document’s details but not download its files. Downloading needs a separate permission.</Notice>}
            {message && <Notice tone="success">{message}</Notice>}
            <ActionError failure={download.failure} forbidden="You do not have permission to download this file." />
            <DataTable
              label="Document versions"
              rows={[...detail.versions].sort((a, b) => b.version_number - a.version_number)}
              rowKey={(v) => v.id}
              columns={[
                { header: "Version", cell: (v) => `v${v.version_number}`, nowrap: true },
                { header: "File", cell: (v) => v.display_filename },
                { header: "Size", cell: (v) => `${Math.max(1, Math.round(v.file_size_bytes / 1024))} KB`, nowrap: true },
                { header: "Scan", cell: (v) => <Badge tone={SCAN[v.scan_status]?.[0] ?? "grey"}>{SCAN[v.scan_status]?.[1] ?? v.scan_status}</Badge> },
                { header: "Reason", cell: (v) => v.change_reason },
                { header: "Added", cell: (v) => formatDateTime(v.created_at), nowrap: true },
                ...(canDownload
                  ? [
                      {
                        header: "Download",
                        cell: (v: DocumentDetail["versions"][number]) => (
                          <Button onClick={() => void fetchFile(v.id)} disabled={download.pending} aria-label={`Download version ${v.version_number}`}>
                            Download
                          </Button>
                        ),
                      },
                    ]
                  : []),
              ]}
            />
          </div>
        );
      }}
    </ResourceView>
  );
}

function UploadDialog({ student, onClose, onDone }: { student: SectionProps["student"]; onClose: () => void; onDone: () => void }) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [category, setCategory] = useState("BIRTH_CERTIFICATE");
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<{ title?: string; file?: string }>({});

  async function submit() {
    const next: typeof errors = {};
    if (!title.trim()) next.title = "Enter a title.";
    if (!file) next.file = "Choose a file.";
    setErrors(next);
    if (!file || next.title) return;
    const result = await action.run(() =>
      uploadDocument(trust.id, schoolId, student.id, { category, title: title.trim(), change_reason: "Initial upload", file }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Upload document" submitLabel="Upload" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Category">
        {(props) => (
          <Select {...props} value={category} onChange={(e) => setCategory(e.target.value)}>
            {DOCUMENT_CATEGORIES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Title" error={errors.title}>
        {(props) => <Input {...props} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />}
      </FormField>
      <FormField label="File" error={errors.file} hint="PDF, PNG, JPEG or plain text. The server checks the type, size and content, and scans the file.">
        {(props) => <Input {...props} type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow uploading documents." />
    </FormDialog>
  );
}

function VersionDialog({
  student,
  doc,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  doc: StudentDocument;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<{ reason?: string; file?: string }>({});

  async function submit() {
    const next: typeof errors = {};
    if (!reason.trim()) next.reason = "Say why this version replaces the last.";
    if (!file) next.file = "Choose a file.";
    setErrors(next);
    if (!file || next.reason) return;
    const result = await action.run(() =>
      uploadDocumentVersion(trust.id, schoolId, student.id, doc.id, { file, change_reason: reason.trim(), expected_row_version: doc.row_version }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`New version — ${doc.title}`} submitLabel="Upload version" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">Earlier versions are kept and stay downloadable.</p>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <FormField label="File" error={errors.file}>
        {(props) => <Input {...props} type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow uploading documents." onReload={onStale} />
    </FormDialog>
  );
}

function VerifyDialog({
  student,
  doc,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  doc: StudentDocument;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [status, setStatus] = useState<DocumentVerification>(doc.verification_status);

  async function submit() {
    const result = await action.run(() =>
      verifyDocument(trust.id, schoolId, student.id, doc.id, { expected_row_version: doc.row_version, verification_status: status }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Verification — ${doc.title}`} submitLabel="Record" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Verification level">
        {(props) => (
          <Select {...props} value={status} onChange={(e) => setStatus(e.target.value as DocumentVerification)}>
            {(Object.keys(VERIFICATION) as DocumentVerification[]).map((code) => (
              <option key={code} value={code}>
                {VERIFICATION[code][1]}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow verifying documents." onReload={onStale} />
    </FormDialog>
  );
}

function RetireDialog({
  student,
  doc,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  doc: StudentDocument;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();

  async function submit() {
    const result = await action.run(() => retireDocument(trust.id, schoolId, student.id, doc.id, { expected_row_version: doc.row_version }));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Retire — ${doc.title}`} submitLabel="Retire document" danger pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        A retired document stays in the record with all its versions, but no new versions can be added.
      </p>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow retiring documents." onReload={onStale} />
    </FormDialog>
  );
}
