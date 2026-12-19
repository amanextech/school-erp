"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, DetailList, FormDialog, FormField, Input, Notice, Section, Select, Textarea } from "@/design-system";
import {
  getSensitiveDetails,
  updatePersonalDetails,
  updateSensitiveDetails,
  type PersonalDetailChange,
  type SensitiveDetail,
} from "@/lib/api/students";
import { emailError } from "@/lib/format";

import { PERM, failureText, useStudentScope } from "./common";
import type { SectionProps } from "./student-profile";

const GENDERS = [
  ["FEMALE", "Female"],
  ["MALE", "Male"],
  ["OTHER", "Other"],
  ["UNDISCLOSED", "Prefer not to say"],
] as const;
const BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"];
const ADDRESS_FIELDS = [
  ["line1", "Address line 1"],
  ["line2", "Address line 2"],
  ["city", "City"],
  ["state", "State"],
  ["postal_code", "Postal code"],
  ["country", "Country"],
] as const;

const genderLabel = (value: string | null) => GENDERS.find(([code]) => code === value)?.[1] ?? value ?? "";
const addressText = (address: Record<string, unknown> | null | undefined) =>
  address
    ? Object.values(address)
        .filter((v): v is string => typeof v === "string" && v.trim().length > 0)
        .join(", ")
    : "";

export function PersonalDetails({ student, reload }: SectionProps) {
  const { can } = useStudentScope();
  const [dialog, setDialog] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const personal = student.personal;
  // Writing needs a live record at this school; the server decides.
  const canEdit = can(PERM.manage) && student.record_status === "ACTIVE";

  return (
    <div className="space-y-6">
      {notice && <Notice tone="success">{notice}</Notice>}
      <Section
        title="Personal details"
        description="Gender and contact details. Name and date of birth change only through an identity correction."
        actions={canEdit ? <Button onClick={() => setDialog(true)}>Edit details</Button> : undefined}
      >
        <DetailList
          items={[
            ["Gender", genderLabel(personal?.gender ?? null)],
            ["Contact phone", personal?.contact_phone ?? ""],
            ["Contact email", personal?.contact_email ?? ""],
            ["Address", addressText(personal?.address_json)],
          ]}
        />
        {!canEdit && can(PERM.manage) && (
          <Notice tone="info">This student’s record at this school has ended, so details cannot be changed.</Notice>
        )}
      </Section>
      {can(PERM.sensitiveView) && <SensitiveSection student={student} />}
      {dialog && (
        <EditDialog
          student={student}
          onClose={() => setDialog(false)}
          onSaved={async () => {
            setDialog(false);
            setNotice("Personal details saved.");
            await reload();
          }}
          onStale={() => void reload()}
        />
      )}
    </div>
  );
}

function EditDialog({
  student,
  onClose,
  onSaved,
  onStale,
}: {
  student: SectionProps["student"];
  onClose: () => void;
  onSaved: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const personal = student.personal;
  const action = useAction();
  const existing = personal?.address_json ?? null;
  const [gender, setGender] = useState(personal?.gender ?? "");
  const [phone, setPhone] = useState(personal?.contact_phone ?? "");
  const [email, setEmail] = useState(personal?.contact_email ?? "");
  const [address, setAddress] = useState<Record<string, string>>(() =>
    Object.fromEntries(ADDRESS_FIELDS.map(([key]) => [key, typeof existing?.[key] === "string" ? (existing[key] as string) : ""])),
  );
  const [errors, setErrors] = useState<{ email?: string; none?: string }>({});

  async function submit() {
    const next: PersonalDetailChange = {};
    if (gender !== (personal?.gender ?? "")) next.gender = gender || null;
    if (phone.trim() !== (personal?.contact_phone ?? "")) next.contact_phone = phone.trim() || null;
    if (email.trim() !== (personal?.contact_email ?? "")) next.contact_email = email.trim() || null;
    const merged: Record<string, unknown> = { ...(existing ?? {}) };
    for (const [key] of ADDRESS_FIELDS) {
      const value = address[key].trim();
      if (value) merged[key] = value;
      else delete merged[key];
    }
    if (JSON.stringify(merged) !== JSON.stringify(existing ?? {})) {
      next.address = Object.keys(merged).length ? merged : null;
    }
    const errs: typeof errors = {};
    if (next.contact_email && emailError(next.contact_email)) errs.email = "Enter a valid email address.";
    if (Object.keys(next).length === 0) errs.none = "Nothing has changed.";
    setErrors(errs);
    if (errs.email || errs.none) return;
    const result = await action.run(() =>
      updatePersonalDetails(trust.id, schoolId, student.id, { ...next, expected_row_version: personal?.row_version ?? null }),
    );
    if (result?.ok) onSaved();
  }

  return (
    <FormDialog title="Edit personal details" submitLabel="Save details" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Gender" optional>
        {(props) => (
          <Select {...props} value={gender} onChange={(e) => setGender(e.target.value)}>
            <option value="">Not recorded</option>
            {GENDERS.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Contact phone" optional>
        {(props) => <Input {...props} inputMode="tel" value={phone} maxLength={32} onChange={(e) => setPhone(e.target.value)} />}
      </FormField>
      <FormField label="Contact email" optional error={errors.email}>
        {(props) => <Input {...props} type="email" value={email} maxLength={254} onChange={(e) => setEmail(e.target.value)} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        {ADDRESS_FIELDS.map(([key, label]) => (
          <FormField key={key} label={label} optional>
            {(props) => <Input {...props} value={address[key]} maxLength={200} onChange={(e) => setAddress({ ...address, [key]: e.target.value })} />}
          </FormField>
        ))}
      </div>
      {errors.none && <Notice tone="info">{errors.none}</Notice>}
      <ActionError failure={action.failure} forbidden="Your permissions do not allow changing these details." onReload={onStale} />
    </FormDialog>
  );
}

/** Blood group and the special-needs note: a separate permission, and every reading is audited, so it is loaded on request. */
function SensitiveSection({ student }: { student: SectionProps["student"] }) {
  const { trust, schoolId, can } = useStudentScope();
  const load = useAction();
  const [detail, setDetail] = useState<SensitiveDetail | null | undefined>(undefined);
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const canEdit = can(PERM.sensitiveManage) && student.record_status === "ACTIVE";

  async function show() {
    const result = await load.run(() => getSensitiveDetails(trust.id, schoolId, student.id));
    if (result?.ok) setDetail(result.data);
  }

  return (
    <Section
      title="Sensitive details"
      description="Blood group and a special-needs note. Opening them is recorded in the audit trail."
      actions={
        detail === undefined ? (
          <Button onClick={() => void show()} disabled={load.pending}>
            {load.pending ? "Loading…" : "Show sensitive details"}
          </Button>
        ) : (
          <span className="flex gap-2">
            {canEdit && <Button onClick={() => setEditing(true)}>Edit</Button>}
            <Button
              onClick={() => {
                setDetail(undefined);
                setNotice(null);
              }}
            >
              Hide
            </Button>
          </span>
        )
      }
    >
      {load.failure && <Notice tone="error">{failureText(load.failure)}</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      {detail !== undefined && (
        <DetailList
          items={[
            ["Blood group", detail?.blood_group ?? ""],
            ["Special-needs note", detail?.special_needs_note ?? ""],
          ]}
        />
      )}
      {editing && (
        <SensitiveDialog
          student={student}
          current={detail ?? null}
          onClose={() => setEditing(false)}
          onSaved={(saved) => {
            setEditing(false);
            setDetail(saved);
            setNotice("Sensitive details saved.");
          }}
        />
      )}
    </Section>
  );
}

function SensitiveDialog({
  student,
  current,
  onClose,
  onSaved,
}: {
  student: SectionProps["student"];
  current: SensitiveDetail | null;
  onClose: () => void;
  onSaved: (saved: SensitiveDetail) => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [blood, setBlood] = useState(current?.blood_group ?? "");
  const [note, setNote] = useState(current?.special_needs_note ?? "");

  async function submit() {
    const body: { expected_row_version: number | null; blood_group?: string | null; special_needs_note?: string | null } = {
      expected_row_version: current?.row_version ?? null,
    };
    if (blood !== (current?.blood_group ?? "")) body.blood_group = blood || null;
    if (note.trim() !== (current?.special_needs_note ?? "")) body.special_needs_note = note.trim() || null;
    if (!("blood_group" in body) && !("special_needs_note" in body)) {
      onClose();
      return;
    }
    const result = await action.run(() => updateSensitiveDetails(trust.id, schoolId, student.id, body));
    if (result?.ok) onSaved(result.data);
  }

  return (
    <FormDialog title="Edit sensitive details" submitLabel="Save" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Blood group" optional>
        {(props) => (
          <Select {...props} value={blood} onChange={(e) => setBlood(e.target.value)}>
            <option value="">Not recorded</option>
            {BLOOD_GROUPS.map((group) => (
              <option key={group} value={group}>
                {group}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Special-needs note" optional>
        {(props) => <Textarea {...props} rows={4} value={note} onChange={(e) => setNote(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow changing sensitive details." />
    </FormDialog>
  );
}
