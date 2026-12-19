"use client";

import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { formatBytes, UploadRules, ValidityBadge } from "@/components/trusts/document-common";
import { dayLabel } from "@/components/trusts/legal-common";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select, Textarea } from "@/design-system";
import {
  createSchoolDocument,
  listSchoolDocuments,
  SCHOOL_DOCUMENT_CATEGORIES,
  SCHOOL_UPLOAD_RULES,
  type SchoolDocumentItem,
} from "@/lib/api/school-documents";
import { useResource } from "@/lib/use-resource";

import { ComplianceFrame, useSchoolCompliance, verificationLabel } from "./compliance-common";
import { documentCategory, fileProblem, needsAttention } from "./document-rules";
import { OfficerField } from "./officer-field";
import { SchoolDocumentDetail } from "./school-document-detail";

export function SchoolDocuments() {
  const { orgId, schoolId } = useSchoolCompliance();
  return (
    <ComplianceFrame>
      {/* Keyed so that nothing loaded or selected for one School survives a switch. */}
      <Register key={`${orgId}-${schoolId}`} />
    </ComplianceFrame>
  );
}

/** One document by its own address, so that requirements and evidence can open exactly it. */
export function SchoolDocumentPage() {
  const { orgId, schoolId } = useSchoolCompliance();
  const { documentId } = useParams<{ documentId: string }>();
  const router = useRouter();
  const id = Number(documentId);
  return (
    <ComplianceFrame>
      {Number.isInteger(id) && id > 0 ? (
        <SchoolDocumentDetail
          key={`${orgId}-${schoolId}-${id}`}
          documentId={id}
          onBack={() => router.push(`/trusts/${orgId}/schools/${schoolId}/documents`)}
        />
      ) : (
        <EmptyState title="Document not found">This address does not name a document.</EmptyState>
      )}
    </ComplianceFrame>
  );
}

function Register() {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("ACTIVE");
  const [attention, setAttention] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const list = useResource(
    () => listSchoolDocuments(orgId, schoolId, { category, status }),
    `school-documents-${orgId}-${schoolId}-${category}-${status}`,
  );
  const canManage = can("document.manage");

  if (selected !== null) {
    return (
      <SchoolDocumentDetail
        documentId={selected}
        onBack={() => {
          setSelected(null);
          void list.reload();
        }}
      />
    );
  }

  return (
    <Section
      title="Compliance documents"
      actions={
        canManage ? (
          <Button variant="primary" onClick={() => { setNotice(null); setAdding(true); }}>
            Add document
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-4">
        <Notice>
          This is the School’s own register of certificates and evidence. Recording or verifying a document here is not
          verification by any government authority, and no reminder is sent.
        </Notice>
        {!canManage && <Notice>You can view the register. Changing it needs the document management permission.</Notice>}
        {notice && <Notice tone="success">{notice}</Notice>}
        <div className="grid gap-3 sm:grid-cols-3" role="group" aria-label="Filter documents">
          <FormField label="Category">
            {(props) => (
              <Select {...props} value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="">All categories</option>
                {SCHOOL_DOCUMENT_CATEGORIES.map((c) => (
                  <option key={c} value={c}>{documentCategory(c)}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Record status">
            {(props) => (
              <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="ACTIVE">Active</option>
                <option value="RETIRED">Retired</option>
                <option value="">Active and retired</option>
              </Select>
            )}
          </FormField>
          <div className="self-end">
            <Checkbox checked={attention} onChange={(e) => setAttention(e.target.checked)}>
              Needs attention (renewal or expired)
            </Checkbox>
          </div>
        </div>
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading documents">
          {({ items }) => {
            const rows = attention ? items.filter((i) => needsAttention(i.renewal_state)) : items;
            return rows.length === 0 ? (
              <EmptyState title="No documents">
                {canManage ? "Add the School’s recognition, safety and compliance documents." : "No documents match."}
              </EmptyState>
            ) : (
              <DocumentTable rows={rows} onView={(id) => { setNotice(null); setSelected(id); }} />
            );
          }}
        </ResourceView>
      </div>
      {adding && (
        <CreateDialog
          onClose={() => setAdding(false)}
          onDone={async () => {
            setAdding(false);
            setNotice("Document recorded.");
            await list.reload();
          }}
        />
      )}
    </Section>
  );
}

function DocumentTable({ rows, onView }: { rows: SchoolDocumentItem[]; onView: (id: number) => void }) {
  return (
    <DataTable
      label="Compliance documents"
      rows={rows}
      rowKey={(r) => r.document.id}
      columns={[
        {
          header: "Document",
          cell: ({ document: d }) => (
            <span className="text-left">
              <span className="font-medium text-heading">{d.title}</span>
              <span className="block text-xs text-secondary">
                {documentCategory(d.category)}
                {d.reference_number ? ` · Ref. ${d.reference_number}` : ""}
              </span>
            </span>
          ),
        },
        { header: "Issuing authority", cell: (r) => r.document.issuing_authority },
        {
          header: "Valid until",
          nowrap: true,
          cell: (r) => (r.document.expiry_date ? dayLabel(r.document.expiry_date) : <span className="text-secondary">No expiry date</span>),
        },
        {
          header: "Status",
          cell: (r) => (
            <span className="flex flex-col items-start gap-1">
              <ValidityBadge state={r.renewal_state} />
              {r.document.status !== "ACTIVE" && r.renewal_state !== "RETIRED" && <Badge tone="grey">Retired</Badge>}
            </span>
          ),
        },
        { header: "Verification", cell: (r) => verificationLabel(r.document.verification_status) },
        {
          header: "Actions",
          align: "right",
          cell: (r) => (
            <Button onClick={() => onView(r.document.id)} aria-label={`View ${r.document.title}`}>
              View
            </Button>
          ),
        },
      ]}
    />
  );
}

function CreateDialog({ onClose, onDone }: { onClose: () => void; onDone: () => Promise<void> }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [f, setF] = useState({
    category: "RECOGNITION_CERTIFICATE",
    title: "",
    authority: "",
    reference: "",
    issue: "",
    effective: "",
    expiry: "",
    due: "",
    reminder: "",
    officer: "",
    conditions: "",
  });
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.title.trim()) p.title = "Enter the document title.";
    if (f.effective && f.expiry && f.expiry < f.effective) p.expiry = "The expiry date cannot be before the effective date.";
    if (f.due && f.expiry && f.due > f.expiry) p.due = "Renewal must fall on or before the expiry date.";
    if (f.reminder && (!/^\d+$/.test(f.reminder) || Number(f.reminder) > 3650)) p.reminder = "Enter a number of days between 0 and 3650.";
    const problem = fileProblem(file);
    if (problem) p.file = problem;
    setErrors(p);
    if (Object.keys(p).length || !file) return;
    const result = await run(() =>
      createSchoolDocument(orgId, schoolId, {
        category: f.category,
        title: f.title.trim(),
        issuing_authority: f.authority.trim(),
        reference_number: f.reference.trim(),
        issue_date: f.issue,
        effective_from: f.effective,
        expiry_date: f.expiry,
        renewal_due_on: f.due,
        renewal_reminder_days: f.reminder,
        responsible_membership_id: f.officer,
        conditions_text: f.conditions.trim(),
        file,
      }),
    );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title="Add document" submitLabel="Upload document" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Details can be corrected later, with a reason; the file is replaced by adding a version. Do not enter personal identity numbers.
      </p>
      <ActionError failure={failure} forbidden="You don’t have permission to add documents." />
      <FormField label="Category">
        {(props) => (
          <Select {...props} value={f.category} onChange={set("category")}>
            {SCHOOL_DOCUMENT_CATEGORIES.map((c) => (
              <option key={c} value={c}>{documentCategory(c)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Title" error={errors.title}>
        {(props) => <Input {...props} maxLength={200} value={f.title} onChange={set("title")} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Issuing authority" optional>{(props) => <Input {...props} maxLength={160} value={f.authority} onChange={set("authority")} />}</FormField>
        <FormField label="Reference number" optional>{(props) => <Input {...props} maxLength={100} value={f.reference} onChange={set("reference")} />}</FormField>
        <FormField label="Issue date" optional>{(props) => <Input {...props} type="date" value={f.issue} onChange={set("issue")} />}</FormField>
        <FormField label="Effective from" optional>{(props) => <Input {...props} type="date" value={f.effective} onChange={set("effective")} />}</FormField>
        <FormField label="Expiry date" optional error={errors.expiry}>{(props) => <Input {...props} type="date" value={f.expiry} onChange={set("expiry")} />}</FormField>
        <FormField label="Renewal due on" optional error={errors.due}>{(props) => <Input {...props} type="date" value={f.due} onChange={set("due")} />}</FormField>
        <FormField label="Renewal reminder (days before)" optional error={errors.reminder} hint="Marks it as upcoming; no message is sent.">
          {(props) => <Input {...props} inputMode="numeric" value={f.reminder} onChange={set("reminder")} />}
        </FormField>
      </div>
      <OfficerField value={f.officer} onChange={(officer) => setF({ ...f, officer })} />
      <FormField label="Conditions" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.conditions} onChange={set("conditions")} />}
      </FormField>
      <UploadRules options={SCHOOL_UPLOAD_RULES} />
      <FormField label="File" error={errors.file}>
        {(props) => (
          <Input {...props} type="file" accept={SCHOOL_UPLOAD_RULES.allowed_media_types.join(",")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        )}
      </FormField>
      {pending && <Notice>Uploading {file ? formatBytes(file.size) : ""}. Please keep this window open.</Notice>}
    </FormDialog>
  );
}
