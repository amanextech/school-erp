"use client";

import { useState } from "react";

import { ResourceView, useAction, ActionError } from "@/components/api-states";
import { saveFile, ScanBadge, UploadRules, ValidityBadge } from "@/components/trusts/document-common";
import { VersionsSection } from "@/components/trusts/document-versions";
import { dayLabel } from "@/components/trusts/legal-common";
import { Badge, Button, DetailList, FormDialog, FormField, Input, Notice, Section, Textarea } from "@/design-system";
import {
  downloadSchoolDocument,
  getSchoolDocument,
  retireSchoolDocument,
  SCHOOL_UPLOAD_RULES,
  uploadSchoolDocumentVersion,
  verifySchoolDocument,
  type SchoolDocument,
} from "@/lib/api/school-documents";
import { useResource } from "@/lib/use-resource";

import { NOT_GOVERNMENT, RetireDialog, useSchoolCompliance, verificationLabel, verifiedOn, VerifyDialog } from "./compliance-common";
import { documentCategory, fileProblem } from "./document-rules";
import { EditDocumentDialog } from "./edit-document-dialog";
import { officerName } from "./officer-field";

type Dialog = "edit" | "upload" | "verify" | "retire" | null;

export function SchoolDocumentDetail({ documentId, onBack }: { documentId: number; onBack: () => void }) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const res = useResource(() => getSchoolDocument(orgId, schoolId, documentId), `school-doc-${orgId}-${schoolId}-${documentId}`);
  const download = useAction();

  async function changed(message: string) {
    setDialog(null);
    setNotice(message);
    await res.reload();
  }

  async function fetchFile(versionId?: number) {
    setNotice(null);
    const result = await download.run(() => downloadSchoolDocument(orgId, schoolId, documentId, versionId));
    if (result?.ok) {
      saveFile(result.data.blob, result.data.filename);
      setNotice("Download started.");
    }
  }

  const open = (next: Dialog) => () => {
    setNotice(null);
    setDialog(next);
  };

  return (
    <div className="space-y-4">
      <Button onClick={onBack}>Back to documents</Button>
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={res.resource} onRetry={res.retry} label="Loading document">
        {({ document: doc, renewal_state, versions }) => {
          const active = doc.status === "ACTIVE";
          const current = versions.find((v) => v.id === doc.current_version_id);
          const close = () => setDialog(null);
          const stale = () => void changed("Reloaded the latest document.");
          return (
            <div className="space-y-5">
              <Section
                title={doc.title}
                actions={
                  <>
                    {can("document.manage") && active && <Button onClick={open("edit")}>Correct details</Button>}
                    {can("document.manage") && active && <Button onClick={open("upload")}>Replace file</Button>}
                    {can("document.verify") && active && renewal_state !== "EXPIRED" && current?.scan_status !== "REJECTED" && (
                      <Button onClick={open("verify")}>Verify</Button>
                    )}
                    {can("document.manage") && doc.status !== "RETIRED" && <Button onClick={open("retire")}>Retire</Button>}
                  </>
                }
              >
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Document states">
                    <ValidityBadge state={renewal_state} />
                    {!active && renewal_state !== "RETIRED" && <Badge tone="grey">Retired</Badge>}
                    {current && <ScanBadge state={current.scan_status} />}
                    <Badge tone="grey">{`Verification: ${verificationLabel(doc.verification_status)}`}</Badge>
                  </div>
                  <p className="text-xs text-secondary">
                    Validity comes from the dates. The file’s security scan and the institution’s verification are separate. {NOT_GOVERNMENT}
                  </p>
                  {!active && <Notice>This document is retired. Its files and history are kept and can still be viewed.</Notice>}
                  <DetailList
                    items={[
                      ["Category", documentCategory(doc.category)],
                      ["Reference", doc.reference_number],
                      ["Issuing authority", doc.issuing_authority],
                      ["Issue date", dayLabel(doc.issue_date)],
                      ["Effective from", dayLabel(doc.effective_from)],
                      ["Expiry date", doc.expiry_date ? dayLabel(doc.expiry_date) : "No expiry date"],
                      ["Renewal due", dayLabel(doc.renewal_due_on)],
                      ["Reminder", doc.renewal_reminder_days != null ? `${doc.renewal_reminder_days} days before (no message is sent)` : ""],
                      [
                        "Responsible officer",
                        doc.responsible_membership_id === null
                          ? "Not assigned"
                          : officerName(doc.responsible_officer_name, doc.responsible_membership_id),
                      ],
                      ["Conditions", doc.conditions_text],
                      ["Verification recorded on", verifiedOn(doc.verified_at)],
                      ["Verification notes", doc.verified_at ? doc.verification_notes : null],
                    ]}
                  />
                </div>
              </Section>

              <VersionsSection
                versions={versions}
                currentVersionId={doc.current_version_id}
                canDownload={can("document.download")}
                download={download}
                onDownload={fetchFile}
              />

              {dialog === "edit" && (
                <EditDocumentDialog
                  doc={doc}
                  onClose={close}
                  onDone={(reset) =>
                    void changed(reset ? "Correction saved. The verification was reset: verify the document again." : "Correction saved.")
                  }
                  onStale={stale}
                />
              )}
              {dialog === "upload" && (
                <VersionDialog doc={doc} onClose={close} onDone={() => void changed("New version uploaded. The earlier versions are kept.")} onStale={stale} />
              )}
              {dialog === "verify" && (
                <VerifyDialog
                  title="Verify document"
                  current={doc.verification_status}
                  action={(verification_status, verification_notes) =>
                    verifySchoolDocument(orgId, schoolId, doc.id, {
                      expected_row_version: doc.row_version,
                      verification_status,
                      verification_notes,
                    })
                  }
                  onClose={close}
                  onDone={() => void changed("Verification recorded.")}
                  onStale={stale}
                />
              )}
              {dialog === "retire" && (
                <RetireDialog
                  title="Retire document"
                  intro={`Retiring removes “${doc.title}” from the active register. Its files, versions and evidence links are kept.`}
                  action={(change_reason) =>
                    retireSchoolDocument(orgId, schoolId, doc.id, { expected_row_version: doc.row_version, change_reason })
                  }
                  onClose={close}
                  onDone={() => void changed("Document retired. Its history is kept.")}
                  onStale={stale}
                />
              )}
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}

function VersionDialog({
  doc,
  onClose,
  onDone,
  onStale,
}: {
  doc: SchoolDocument;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [expiry, setExpiry] = useState("");
  const [due, setDue] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    const problem = fileProblem(file);
    if (problem) p.file = problem;
    if (!reason.trim()) p.reason = "Say why the file is being replaced.";
    const until = expiry || doc.expiry_date;
    const renewal = due || doc.renewal_due_on;
    if (until && renewal && renewal > until) p.due = "Renewal must fall on or before the expiry date.";
    setErrors(p);
    if (Object.keys(p).length || !file) return;
    const result = await run(() =>
      uploadSchoolDocumentVersion(orgId, schoolId, doc.id, {
        file,
        change_reason: reason.trim(),
        expected_row_version: doc.row_version,
        expiry_date: expiry,
        renewal_due_on: due,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Replace file" submitLabel="Upload new version" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        This becomes version {doc.current_version_number + 1}. Earlier versions are kept unchanged. The new version needs
        its own verification.
      </p>
      <UploadRules options={SCHOOL_UPLOAD_RULES} />
      <FormField label="File" error={errors.file}>
        {(props) => (
          <Input {...props} type="file" accept={SCHOOL_UPLOAD_RULES.allowed_media_types.join(",")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        )}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="New expiry date" optional hint="Leave blank to keep the current one.">
          {(props) => <Input {...props} type="date" value={expiry} onChange={(e) => setExpiry(e.target.value)} />}
        </FormField>
        <FormField label="New renewal due date" optional error={errors.due}>
          {(props) => <Input {...props} type="date" value={due} onChange={(e) => setDue(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to upload files." onReload={onStale} />
    </FormDialog>
  );
}
