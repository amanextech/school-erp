"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section } from "@/design-system";
import {
  addEmergencyContact,
  endEmergencyContact,
  listEmergencyContacts,
  updateEmergencyContact,
  type EmergencyContact,
} from "@/lib/api/students";
import { formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { MaskingNotice, PERM, PersonPicker, personRequest, useStudentScope, type PersonChoice } from "./common";
import type { SectionProps } from "./student-profile";

type Dialog = { kind: "add" } | { kind: "edit" | "end"; row: EmergencyContact } | null;

const PRIORITY_HINT = "1 is called first. Each current contact needs a different priority.";

function parsePriority(text: string): number | null {
  const value = Number(text);
  return Number.isInteger(value) && value >= 1 && value <= 99 ? value : null;
}

export function EmergencyContacts({ student }: SectionProps) {
  const { trust, schoolId, can } = useStudentScope();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const { resource, reload, retry } = useResource(
    () => listEmergencyContacts(trust.id, schoolId, student.id),
    `contacts-${trust.id}-${schoolId}-${student.id}`,
  );
  const canManage = can(PERM.relationshipManage) && student.record_status === "ACTIVE";

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await reload();
  }

  return (
    <Section
      title="Emergency contacts"
      description="People the school may call, in priority order. A contact is not a user and gets no access to the student’s record."
      actions={canManage ? <Button onClick={() => setDialog({ kind: "add" })}>Add contact</Button> : undefined}
    >
      <MaskingNotice visible={can(PERM.contactView)} />
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={resource} onRetry={retry} label="Loading emergency contacts">
        {(data) => {
          const current = data.items.filter((c) => c.is_current && c.status === "ACTIVE").sort((a, b) => a.priority - b.priority);
          const past = data.items.filter((c) => !(c.is_current && c.status === "ACTIVE"));
          const table = (rows: EmergencyContact[], label: string, history: boolean) => (
            <DataTable
              label={label}
              rows={rows}
              rowKey={(c) => c.id}
              columns={[
                { header: "Priority", cell: (c) => c.priority, nowrap: true },
                {
                  header: "Contact",
                  cell: (c) => (
                    <span>
                      <span className="font-semibold text-heading">{c.person.full_name}</span>
                      <span className="block text-xs text-secondary">
                        {[c.person.mobile_number, c.person.alternate_number].filter(Boolean).join(" · ") || "No phone number"}
                      </span>
                    </span>
                  ),
                },
                { header: "Relationship", cell: (c) => c.relationship_label },
                {
                  header: "Pickup",
                  cell: (c) => (c.is_authorized_pickup ? <Badge tone="blue">Authorized pickup</Badge> : <span className="text-secondary">—</span>),
                },
                {
                  header: history ? "Period" : "Since",
                  nowrap: true,
                  cell: (c) => (history ? `${formatDate(c.started_on)} – ${c.ended_on ? formatDate(c.ended_on) : "—"}` : formatDate(c.started_on)),
                },
                ...(history || !canManage
                  ? []
                  : [
                      {
                        header: "Actions",
                        cell: (c: EmergencyContact) => (
                          <span className="flex flex-wrap gap-2">
                            <Button onClick={() => setDialog({ kind: "edit", row: c })}>Edit</Button>
                            <Button onClick={() => setDialog({ kind: "end", row: c })}>End</Button>
                          </span>
                        ),
                      },
                    ]),
              ]}
            />
          );
          return (
            <div className="space-y-5">
              {current.length === 0 ? (
                <EmptyState title="No current emergency contacts">
                  {canManage ? "Add at least one person the school can call." : "No emergency contact is recorded."}
                </EmptyState>
              ) : (
                table(current, "Current emergency contacts", false)
              )}
              {past.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-sm font-semibold text-heading">Past contacts</h3>
                  {table(past, "Past emergency contacts", true)}
                </div>
              )}
            </div>
          );
        }}
      </ResourceView>
      {dialog?.kind === "add" && <AddDialog student={student} onClose={() => setDialog(null)} onDone={() => void done("Emergency contact added.")} />}
      {dialog?.kind === "edit" && (
        <EditDialog student={student} row={dialog.row} onClose={() => setDialog(null)} onDone={() => void done("Emergency contact updated.")} onStale={() => void reload()} />
      )}
      {dialog?.kind === "end" && (
        <EndDialog student={student} row={dialog.row} onClose={() => setDialog(null)} onDone={() => void done("Emergency contact ended.")} onStale={() => void reload()} />
      )}
    </Section>
  );
}

function AddDialog({ student, onClose, onDone }: { student: SectionProps["student"]; onClose: () => void; onDone: () => void }) {
  const { trust, schoolId, can } = useStudentScope();
  const action = useAction();
  const [choice, setChoice] = useState<PersonChoice | null>(null);
  const [label, setLabel] = useState("");
  const [priority, setPriority] = useState("1");
  const [pickup, setPickup] = useState(false);
  const [since, setSince] = useState("");
  const [errors, setErrors] = useState<{ name?: string; email?: string; choice?: string; label?: string; priority?: string }>({});

  async function submit() {
    const person = personRequest(choice);
    const next: typeof errors = person.ok ? {} : { ...person.errors };
    if (!label.trim()) next.label = "Describe how this person is related, for example “Aunt”.";
    const value = parsePriority(priority);
    if (value === null) next.priority = "Enter a whole number from 1 to 99.";
    setErrors(next);
    if (!person.ok || Object.keys(next).length > 0 || value === null) return;
    const result = await action.run(() =>
      addEmergencyContact(trust.id, schoolId, student.id, {
        person_id: person.person_id,
        new_person: person.new_person,
        relationship_label: label.trim(),
        priority: value,
        is_authorized_pickup: pickup,
        started_on: since || null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Add emergency contact" submitLabel="Add contact" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <PersonPicker organizationId={trust.id} schoolId={schoolId} canCreate={can(PERM.relationshipManage)} value={choice} onChange={setChoice} errors={errors} />
      <FormField label="Relationship to the student" error={errors.label}>
        {(props) => <Input {...props} value={label} maxLength={60} onChange={(e) => setLabel(e.target.value)} />}
      </FormField>
      <FormField label="Priority" hint={PRIORITY_HINT} error={errors.priority}>
        {(props) => <Input {...props} inputMode="numeric" value={priority} maxLength={2} onChange={(e) => setPriority(e.target.value)} />}
      </FormField>
      <FormField label="Since" optional hint="Defaults to today.">
        {(props) => <Input {...props} type="date" value={since} max={todayAtInstitution()} onChange={(e) => setSince(e.target.value)} />}
      </FormField>
      <Checkbox checked={pickup} onChange={(e) => setPickup(e.target.checked)}>
        May collect the student from school
      </Checkbox>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow adding emergency contacts." />
    </FormDialog>
  );
}

function EditDialog({
  student,
  row,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  row: EmergencyContact;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [label, setLabel] = useState(row.relationship_label);
  const [priority, setPriority] = useState(String(row.priority));
  const [pickup, setPickup] = useState(row.is_authorized_pickup);
  const [errors, setErrors] = useState<{ label?: string; priority?: string }>({});

  async function submit() {
    const next: typeof errors = {};
    if (!label.trim()) next.label = "Describe how this person is related.";
    const value = parsePriority(priority);
    if (value === null) next.priority = "Enter a whole number from 1 to 99.";
    setErrors(next);
    if (value === null || next.label) return;
    const body: { expected_row_version: number; relationship_label?: string; priority?: number; is_authorized_pickup?: boolean } = {
      expected_row_version: row.row_version,
    };
    if (label.trim() !== row.relationship_label) body.relationship_label = label.trim();
    if (value !== row.priority) body.priority = value;
    if (pickup !== row.is_authorized_pickup) body.is_authorized_pickup = pickup;
    if (Object.keys(body).length === 1) {
      onClose();
      return;
    }
    const result = await action.run(() => updateEmergencyContact(trust.id, schoolId, student.id, row.id, body));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Edit contact — ${row.person.full_name}`} submitLabel="Save" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Relationship to the student" error={errors.label}>
        {(props) => <Input {...props} value={label} maxLength={60} onChange={(e) => setLabel(e.target.value)} />}
      </FormField>
      <FormField label="Priority" hint={PRIORITY_HINT} error={errors.priority}>
        {(props) => <Input {...props} inputMode="numeric" value={priority} maxLength={2} onChange={(e) => setPriority(e.target.value)} />}
      </FormField>
      <Checkbox checked={pickup} onChange={(e) => setPickup(e.target.checked)}>
        May collect the student from school
      </Checkbox>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow changing this contact." onReload={onStale} />
    </FormDialog>
  );
}

function EndDialog({
  student,
  row,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  row: EmergencyContact;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [endedOn, setEndedOn] = useState("");

  async function submit() {
    const result = await action.run(() =>
      endEmergencyContact(trust.id, schoolId, student.id, row.id, { expected_row_version: row.row_version, ended_on: endedOn || null }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`End contact — ${row.person.full_name}`} submitLabel="End contact" danger pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">The contact is kept as history and its priority becomes free for another person.</p>
      <FormField label="Ended on" optional hint="Defaults to today.">
        {(props) => <Input {...props} type="date" value={endedOn} max={todayAtInstitution()} onChange={(e) => setEndedOn(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow ending this contact." onReload={onStale} />
    </FormDialog>
  );
}
