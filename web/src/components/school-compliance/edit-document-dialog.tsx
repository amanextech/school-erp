"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { FormDialog, FormField, Input, Notice, Select, Textarea } from "@/design-system";
import { SCHOOL_DOCUMENT_CATEGORIES, updateSchoolDocument, type SchoolDocument } from "@/lib/api/school-documents";

import { useSchoolCompliance } from "./compliance-common";
import { documentCategory } from "./document-rules";
import { OfficerField } from "./officer-field";

/** The server resets verification when one of these changes. */
const MATERIAL = ["title", "category", "issuing_authority", "reference_number", "issue_date", "effective_from", "expiry_date", "conditions_text"];

const values = (doc: SchoolDocument): Record<string, string> => ({
  title: doc.title,
  category: doc.category,
  issuing_authority: doc.issuing_authority ?? "",
  reference_number: doc.reference_number ?? "",
  issue_date: doc.issue_date ?? "",
  effective_from: doc.effective_from ?? "",
  expiry_date: doc.expiry_date ?? "",
  renewal_due_on: doc.renewal_due_on ?? "",
  renewal_reminder_days: doc.renewal_reminder_days?.toString() ?? "",
  responsible_membership_id: doc.responsible_membership_id?.toString() ?? "",
  retention_classification: doc.retention_classification,
  conditions_text: doc.conditions_text ?? "",
});

const NUMERIC = ["renewal_reminder_days", "responsible_membership_id"];

/** Correct the details of a document. Its files and versions are never changed. */
export function EditDocumentDialog({
  doc,
  onDone,
  onClose,
  onStale,
}: {
  doc: SchoolDocument;
  onDone: (reset: boolean) => void;
  onClose: () => void;
  onStale: () => void;
}) {
  const { orgId, schoolId } = useSchoolCompliance();
  const initial = values(doc);
  const [f, setF] = useState(initial);
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const changed = Object.keys(f).filter((k) => f[k].trim() !== initial[k]);
  const resets = doc.verification_status !== "INSTITUTION_PROVIDED" && changed.some((k) => MATERIAL.includes(k));

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.title.trim()) p.title = "Enter the document title.";
    if (f.effective_from && f.expiry_date && f.expiry_date < f.effective_from) p.expiry_date = "The expiry date cannot be before the effective date.";
    if (f.renewal_due_on && f.expiry_date && f.renewal_due_on > f.expiry_date) p.renewal_due_on = "Renewal must fall on or before the expiry date.";
    const days = f.renewal_reminder_days.trim();
    if (days && (!/^\d+$/.test(days) || Number(days) > 3650)) p.renewal_reminder_days = "Enter a number of days between 0 and 3650.";
    if (!changed.length) p.form = "Nothing has been changed.";
    if (!reason.trim()) p.reason = "Say what was wrong.";
    setErrors(p);
    if (Object.keys(p).length) return;
    // Only what was changed is sent, so an untouched field is never rewritten.
    const changes = Object.fromEntries(
      changed.map((k) => {
        const value = f[k].trim();
        return [k, value === "" ? null : NUMERIC.includes(k) ? Number(value) : value];
      }),
    );
    const result = await run(() =>
      updateSchoolDocument(orgId, schoolId, doc.id, {
        expected_row_version: doc.row_version,
        change_reason: reason.trim(),
        ...changes,
      }),
    );
    if (result?.ok) onDone(resets);
  }

  const text = (key: string, label: string, max: number, optional = true) => (
    <FormField label={label} optional={optional} error={errors[key]}>
      {(props) => <Input {...props} maxLength={max} value={f[key]} onChange={set(key)} />}
    </FormField>
  );
  const date = (key: string, label: string) => (
    <FormField label={label} optional error={errors[key]}>
      {(props) => <Input {...props} type="date" value={f[key]} onChange={set(key)} />}
    </FormField>
  );

  return (
    <FormDialog title="Correct details" submitLabel="Save correction" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Correct how this document is recorded. To change the file itself, use Replace file. The old and new values and
        your reason are kept.
      </p>
      {resets && <Notice tone="warning">These changes reset the verification: the document will need verifying again.</Notice>}
      {errors.form && <Notice tone="error">{errors.form}</Notice>}
      <ActionError failure={failure} forbidden="You don’t have permission to correct documents." onReload={onStale} />
      {text("title", "Title", 200, false)}
      <FormField label="Category">
        {(props) => (
          <Select {...props} value={f.category} onChange={set("category")}>
            {SCHOOL_DOCUMENT_CATEGORIES.map((c) => (
              <option key={c} value={c}>{documentCategory(c)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        {text("issuing_authority", "Issuing authority", 160)}
        {text("reference_number", "Reference number", 100)}
        {date("issue_date", "Issue date")}
        {date("effective_from", "Effective from")}
        {date("expiry_date", "Expiry date")}
        {date("renewal_due_on", "Renewal due on")}
        {text("renewal_reminder_days", "Renewal reminder (days before)", 4)}
        {text("retention_classification", "Retention classification", 40, false)}
      </div>
      <OfficerField
        value={f.responsible_membership_id}
        current={doc.responsible_officer_name}
        onChange={(responsible_membership_id) => setF({ ...f, responsible_membership_id })}
      />
      <FormField label="Conditions" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={1000} value={f.conditions_text} onChange={set("conditions_text")} />}
      </FormField>
      <FormField label="Reason for the correction" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
    </FormDialog>
  );
}
