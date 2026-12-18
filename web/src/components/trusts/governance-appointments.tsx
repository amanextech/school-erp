"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  Checkbox,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  Textarea,
} from "@/design-system";
import {
  cancelAppointment,
  createAppointment,
  endAppointment,
  listAppointments,
  updateAppointment,
  type Appointment,
  type AppointmentFilters,
} from "@/lib/api/governance-register";
import type { Organization } from "@/lib/api/organizations";
import { useResource } from "@/lib/use-resource";

import { dayLabel, humanize, todayIn } from "./legal-common";
import type { GovData } from "./governance-register";

export const NO_AUTHORITY_NOTE =
  "A representative designation records who may act for the institution, and for what purpose. It creates no sign-in account, role, membership or application permission, and it is not a digital signing authority.";

const STATE_TONE: Record<string, "green" | "blue" | "grey" | "red"> = {
  CURRENT: "green",
  FUTURE: "blue",
  PAST: "grey",
  CANCELLED: "red",
};

type Dialog =
  | { kind: "appoint"; seed?: Appointment }
  | { kind: "edit" | "end" | "cancel"; row: Appointment }
  | null;

export type Mode = "all" | "representatives" | "history";

/** One list of appointments, used for offices, for representatives and (read-only) for history. */
export function AppointmentsSection({
  trust,
  data,
  mode,
  canManage,
  onChanged,
}: {
  trust: Organization;
  data: GovData;
  mode: Mode;
  canManage: boolean;
  onChanged: (message: string) => Promise<void>;
}) {
  const history = mode === "history";
  const reps = mode === "representatives";
  const [body, setBody] = useState("");
  const [person, setPerson] = useState("");
  const [state, setState] = useState(history ? "PAST" : "");
  const [repsOnly, setRepsOnly] = useState(false);
  const [dialog, setDialog] = useState<Dialog>(null);
  const filters: AppointmentFilters = {
    ...(body ? { body_id: Number(body) } : {}),
    ...(person ? { person_id: Number(person) } : {}),
    ...(state ? { state } : {}),
    ...(reps || repsOnly ? { representatives_only: true } : {}),
  };
  const key = `gov-appts-${trust.id}-${mode}-${data.version}-${JSON.stringify(filters)}`;
  const { resource, retry } = useResource(() => listAppointments(trust.id, filters), key);

  const person_ = (id: number) => data.members.find((m) => m.id === id)?.full_name ?? `Member #${id}`;
  const body_ = (id: number) => data.bodies.find((b) => b.id === id)?.name ?? `Body #${id}`;
  const readOnly = history || !canManage;

  async function done(message: string) {
    setDialog(null);
    await onChanged(message);
  }

  return (
    <Section
      title={history ? "Past and cancelled appointments" : reps ? "Authorized institutional representatives" : "Offices & appointments"}
      actions={
        !readOnly ? (
          <Button variant="primary" onClick={() => setDialog({ kind: "appoint" })}>
            {reps ? "Designate representative" : "Appoint"}
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-4">
        {reps && <Notice>{NO_AUTHORITY_NOTE}</Notice>}
        {history && (
          <p className="text-sm text-secondary">
            Historical records are read-only. A person who served earlier can be appointed again from
            Offices &amp; appointments; that creates a new record and keeps the old one.
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <FormField label="Governing body">
            {(props) => (
              <Select {...props} value={body} onChange={(e) => setBody(e.target.value)}>
                <option value="">All bodies</option>
                {data.bodies.map((b) => (
                  <option key={b.id} value={b.id}>{b.name}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Member">
            {(props) => (
              <Select {...props} value={person} onChange={(e) => setPerson(e.target.value)}>
                <option value="">All members</option>
                {data.members.map((m) => (
                  <option key={m.id} value={m.id}>{m.full_name}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Tenure">
            {(props) => (
              <Select {...props} value={state} onChange={(e) => setState(e.target.value)}>
                {!history && <option value="">All</option>}
                {data.options.tenure_states.map((s) => (
                  <option key={s} value={s}>{humanize(s)}</option>
                ))}
              </Select>
            )}
          </FormField>
          {history && !reps && (
            <div className="self-end">
              <Checkbox checked={repsOnly} onChange={(e) => setRepsOnly(e.target.checked)}>
                Representatives only
              </Checkbox>
            </div>
          )}
        </div>
        <ResourceView resource={resource} onRetry={retry} label="Loading appointments">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState title={history ? "No matching historical appointments" : reps ? "No representatives designated" : "No appointments yet"}>
                {!readOnly && !history ? "Appoint a governance member to a body to begin." : "Nothing matches these filters."}
              </EmptyState>
            ) : (
              <DataTable
                label={reps ? "Authorized representatives" : "Appointments"}
                rows={items}
                rowKey={(r) => r.id}
                columns={[
                  { header: "Member", cell: (r) => person_(r.person_id) },
                  { header: "Body", cell: (r) => body_(r.body_id) },
                  {
                    header: reps ? "Designation and authority" : "Office",
                    cell: (r) => (
                      <span className="space-y-1 text-left">
                        <span className="block">{r.designation}</span>
                        {r.is_office_bearer && <Badge tone="blue">Office bearer</Badge>}{" "}
                        {r.is_authorized_representative && <Badge tone="amber">Authorized representative</Badge>}
                        {r.is_authorized_representative && r.representation_purpose && (
                          <span className="block text-xs text-secondary">Purpose: {r.representation_purpose}</span>
                        )}
                      </span>
                    ),
                  },
                  {
                    header: "Tenure",
                    cell: (r) => (
                      <span className="text-left">
                        {dayLabel(r.effective_from)} – {r.effective_to ? dayLabel(r.effective_to) : "open"}
                        {r.tenure_label && <span className="block text-xs text-secondary">{r.tenure_label}</span>}
                        {r.cessation_kind && (
                          <span className="block text-xs text-secondary">{humanize(r.cessation_kind)}</span>
                        )}
                      </span>
                    ),
                  },
                  {
                    header: "State",
                    cell: (r) => <Badge tone={STATE_TONE[r.tenure_state] ?? "grey"}>{humanize(r.tenure_state)}</Badge>,
                  },
                  ...(readOnly
                    ? []
                    : [
                        {
                          header: "Actions",
                          align: "right" as const,
                          cell: (r: Appointment) => (
                            <span className="flex flex-wrap justify-end gap-2">
                              {r.status === "ACTIVE" && <Button onClick={() => setDialog({ kind: "edit", row: r })}>Edit</Button>}
                              {r.status === "ACTIVE" && r.tenure_state !== "FUTURE" && r.tenure_state !== "PAST" && (
                                <Button onClick={() => setDialog({ kind: "end", row: r })}>End tenure</Button>
                              )}
                              {r.tenure_state === "FUTURE" && r.status === "ACTIVE" && (
                                <Button onClick={() => setDialog({ kind: "cancel", row: r })}>Cancel</Button>
                              )}
                              {(r.status === "ENDED" || r.tenure_state === "PAST") && (
                                <Button onClick={() => setDialog({ kind: "appoint", seed: r })}>Reappoint</Button>
                              )}
                            </span>
                          ),
                        },
                      ]),
                ]}
              />
            )
          }
        </ResourceView>
      </div>
      {dialog?.kind === "appoint" && (
        <AppointDialog
          trust={trust}
          data={data}
          seed={dialog.seed}
          representative={reps || !!dialog.seed?.is_authorized_representative}
          onClose={() => setDialog(null)}
          onDone={() => done(dialog.seed ? "Reappointed. The earlier record is kept." : reps ? "Representative designated." : "Appointment recorded.")}
        />
      )}
      {dialog?.kind === "edit" && (
        <EditDialog trust={trust} row={dialog.row} onClose={() => setDialog(null)} onDone={() => done("Appointment updated.")} onStale={() => void done("Reloaded the latest appointments.")} />
      )}
      {dialog?.kind === "end" && (
        <EndDialog trust={trust} data={data} row={dialog.row} onClose={() => setDialog(null)} onDone={() => done("Tenure ended. The record is kept.")} onStale={() => void done("Reloaded the latest appointments.")} />
      )}
      {dialog?.kind === "cancel" && (
        <CancelDialog trust={trust} row={dialog.row} onClose={() => setDialog(null)} onDone={() => done("Appointment cancelled. The record is kept.")} onStale={() => void done("Reloaded the latest appointments.")} />
      )}
    </Section>
  );
}

function AppointDialog({
  trust, data, seed, representative, onClose, onDone,
}: {
  trust: Organization;
  data: GovData;
  seed?: Appointment;
  representative: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const today = todayIn(trust.timezone);
  const activeBodies = data.bodies.filter((b) => b.status === "ACTIVE");
  const activeMembers = data.members.filter((m) => m.status === "ACTIVE");
  const [bodyId, setBodyId] = useState(seed ? String(seed.body_id) : "");
  const [personId, setPersonId] = useState(seed ? String(seed.person_id) : "");
  const [designation, setDesignation] = useState(seed?.designation ?? (representative ? "Authorized Institutional Representative" : ""));
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState("");
  const [appointedOn, setAppointedOn] = useState("");
  const [reference, setReference] = useState("");
  const [label, setLabel] = useState(seed?.tenure_label ?? "");
  const [bearer, setBearer] = useState(seed?.is_office_bearer ?? false);
  const [isRep, setIsRep] = useState(representative);
  const [purpose, setPurpose] = useState(seed?.representation_purpose ?? "");
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!bodyId) p.body = "Choose the governing body.";
    if (!personId) p.person = "Choose the member.";
    if (!designation.trim()) p.designation = "Enter the office or designation.";
    if (!from) p.from = "Enter the start date.";
    if (to && from && to < from) p.to = "The end date cannot be before the start date.";
    if (isRep && !purpose.trim()) p.purpose = "State what the representative may act for.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      createAppointment(trust.id, {
        body_id: Number(bodyId),
        person_id: Number(personId),
        designation: designation.trim(),
        effective_from: from,
        effective_to: to || null,
        appointed_on: appointedOn || null,
        is_office_bearer: bearer,
        is_authorized_representative: isRep,
        representation_purpose: isRep ? purpose.trim() : null,
        appointment_reference: reference.trim() || null,
        tenure_label: label.trim() || null,
        notes: notes.trim() || null,
      }),
    );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog
      title={seed ? "Reappoint" : representative ? "Designate authorized representative" : "Appoint to a governing body"}
      submitLabel={seed ? "Record reappointment" : "Record appointment"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      {seed && (
        <p className="text-sm text-secondary">
          This creates a new appointment. The earlier record keeps its dates and reason for ending.
        </p>
      )}
      {isRep && <Notice>{NO_AUTHORITY_NOTE}</Notice>}
      <FormField label="Governing body" error={errors.body}>
        {(props) => (
          <Select {...props} value={bodyId} onChange={(e) => setBodyId(e.target.value)}>
            <option value="">Choose…</option>
            {activeBodies.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Member" error={errors.person}>
        {(props) => (
          <Select {...props} value={personId} onChange={(e) => setPersonId(e.target.value)}>
            <option value="">Choose…</option>
            {activeMembers.map((m) => (
              <option key={m.id} value={m.id}>{m.full_name}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Office or designation" error={errors.designation} hint="Choose a suggestion or type your own.">
        {(props) => (
          <>
            <Input {...props} list="gov-designations" maxLength={100} value={designation} onChange={(e) => setDesignation(e.target.value)} />
            <datalist id="gov-designations">
              {data.options.suggested_designations.map((d) => (<option key={d} value={d} />))}
            </datalist>
          </>
        )}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Tenure starts" error={errors.from}>
          {(props) => <Input {...props} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Tenure ends" optional error={errors.to} hint="Leave empty for an open tenure.">
          {(props) => <Input {...props} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
        <FormField label="Appointed on" optional>
          {(props) => <Input {...props} type="date" value={appointedOn} onChange={(e) => setAppointedOn(e.target.value)} />}
        </FormField>
        <FormField label="Tenure label" optional>
          {(props) => <Input {...props} maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Appointment reference" optional>
        {(props) => <Input {...props} maxLength={120} value={reference} onChange={(e) => setReference(e.target.value)} />}
      </FormField>
      <Checkbox checked={bearer} onChange={(e) => setBearer(e.target.checked)}>Office bearer</Checkbox>
      <Checkbox checked={isRep} disabled={representative} onChange={(e) => setIsRep(e.target.checked)}>
        Authorized institutional representative
      </Checkbox>
      {isRep && (
        <FormField label="What the representative may act for" error={errors.purpose}>
          {(props) => <Textarea {...props} rows={2} maxLength={300} value={purpose} onChange={(e) => setPurpose(e.target.value)} />}
        </FormField>
      )}
      <FormField label="Notes" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage the governance register." />
    </FormDialog>
  );
}

function EditDialog({
  trust, row, onClose, onDone, onStale,
}: {
  trust: Organization;
  row: Appointment;
  onClose: () => void;
  onDone: () => Promise<void>;
  onStale: () => void;
}) {
  const [reference, setReference] = useState(row.appointment_reference ?? "");
  const [notes, setNotes] = useState(row.notes ?? "");
  const [label, setLabel] = useState(row.tenure_label ?? "");
  const [bearer, setBearer] = useState(row.is_office_bearer);
  const [purpose, setPurpose] = useState(row.representation_purpose ?? "");
  const [end, setEnd] = useState(row.effective_to ?? "");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();

  async function submit() {
    const body: Parameters<typeof updateAppointment>[2] = { expected_row_version: row.row_version };
    if (reference.trim() !== (row.appointment_reference ?? "")) body.appointment_reference = reference.trim() || null;
    if (notes.trim() !== (row.notes ?? "")) body.notes = notes.trim() || null;
    if (label.trim() !== (row.tenure_label ?? "")) body.tenure_label = label.trim() || null;
    if (bearer !== row.is_office_bearer) body.is_office_bearer = bearer;
    if (row.is_authorized_representative && purpose.trim() !== (row.representation_purpose ?? "")) {
      if (!purpose.trim()) return setError("A representative needs a stated purpose.");
      body.representation_purpose = purpose.trim();
    }
    if (end !== (row.effective_to ?? "")) {
      if (!reason.trim()) return setError("Say why the end date is being changed.");
      body.effective_to = end || null;
      body.change_reason = reason.trim();
    }
    if (Object.keys(body).length === 1) return setError("Change at least one detail before saving.");
    setError(undefined);
    const result = await run(() => updateAppointment(trust.id, row.id, body));
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title="Edit appointment" submitLabel="Save changes" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The member, body, office and start date are fixed. To change them, end this appointment and record a new one.
      </p>
      {error && <Notice tone="error">{error}</Notice>}
      <FormField label="Appointment reference" optional>
        {(props) => <Input {...props} maxLength={120} value={reference} onChange={(e) => setReference(e.target.value)} />}
      </FormField>
      <FormField label="Tenure label" optional>
        {(props) => <Input {...props} maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />}
      </FormField>
      <Checkbox checked={bearer} onChange={(e) => setBearer(e.target.checked)}>Office bearer</Checkbox>
      {row.is_authorized_representative && (
        <FormField label="What the representative may act for">
          {(props) => <Textarea {...props} rows={2} maxLength={300} value={purpose} onChange={(e) => setPurpose(e.target.value)} />}
        </FormField>
      )}
      <FormField label="Recorded end of tenure" optional hint="Changing this needs a reason.">
        {(props) => <Input {...props} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />}
      </FormField>
      {end !== (row.effective_to ?? "") && (
        <FormField label="Reason for the change">
          {(props) => <Input {...props} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}
        </FormField>
      )}
      <FormField label="Notes" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage the governance register." onReload={onStale} />
    </FormDialog>
  );
}

function EndDialog({
  trust, data, row, onClose, onDone, onStale,
}: {
  trust: Organization;
  data: GovData;
  row: Appointment;
  onClose: () => void;
  onDone: () => Promise<void>;
  onStale: () => void;
}) {
  const today = todayIn(trust.timezone);
  const [kind, setKind] = useState(data.options.cessation_kinds[0] ?? "");
  const [date, setDate] = useState(today);
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!date) p.date = "Enter the last day of tenure.";
    else if (date > today) p.date = "The last day cannot be in the future.";
    else if (date < row.effective_from) p.date = "The last day cannot be before the appointment started.";
    if (kind !== "TENURE_COMPLETED" && !reason.trim()) p.reason = "Say why the tenure is ending.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      endAppointment(trust.id, row.id, {
        expected_row_version: row.row_version,
        cessation_kind: kind,
        cessation_date: date,
        reason: reason.trim() || null,
      }),
    );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title="End tenure" submitLabel="End tenure" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Ending a tenure keeps the record. It is not deleted and the dates cannot be edited afterwards.
      </p>
      <FormField label="How it ended">
        {(props) => (
          <Select {...props} value={kind} onChange={(e) => setKind(e.target.value)}>
            {data.options.cessation_kinds.map((k) => (
              <option key={k} value={k}>{humanize(k)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Last day of tenure" error={errors.date}>
        {(props) => <Input {...props} type="date" max={today} value={date} onChange={(e) => setDate(e.target.value)} />}
      </FormField>
      <FormField label="Reason" optional={kind === "TENURE_COMPLETED"} error={errors.reason}>
        {(props) => <Input {...props} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage the governance register." onReload={onStale} />
    </FormDialog>
  );
}

function CancelDialog({
  trust, row, onClose, onDone, onStale,
}: {
  trust: Organization;
  row: Appointment;
  onClose: () => void;
  onDone: () => Promise<void>;
  onStale: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!reason.trim()) return setError("Say why the appointment is being cancelled.");
    setError(undefined);
    const result = await run(() =>
      cancelAppointment(trust.id, row.id, { expected_row_version: row.row_version, reason: reason.trim() }),
    );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title="Cancel future appointment" submitLabel="Cancel appointment" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">Only an appointment that has not started can be cancelled. The record is kept.</p>
      <FormField label="Reason" error={error}>
        {(props) => <Input {...props} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage the governance register." onReload={onStale} />
    </FormDialog>
  );
}
