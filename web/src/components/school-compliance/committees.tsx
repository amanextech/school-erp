"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { saveFile } from "@/components/trusts/document-common";
import { dayLabel, humanize } from "@/components/trusts/legal-common";
import {
  Badge,
  Button,
  Checkbox,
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
} from "@/design-system";
import { listMembers } from "@/lib/api/organizations";
import {
  attachAppointmentDocument,
  COMMITTEE_STATUSES,
  COMMITTEE_TYPES,
  createCommittee,
  createCommitteeAppointment,
  createCommitteePerson,
  endCommitteeAppointment,
  listAppointmentDocuments,
  listCommitteeAppointments,
  listCommitteePeople,
  listCommittees,
  updateCommittee,
  type Committee,
  type CommitteeAppointment,
  type CommitteePerson,
} from "@/lib/api/school-committees";
import { downloadSchoolDocument, listSchoolDocuments } from "@/lib/api/school-documents";
import { emailError, formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { useSchoolCompliance } from "./compliance-common";
import { DocumentName } from "./document-link";
import { APPOINTMENT_ROLES, EvidencePicker } from "./evidence-picker";

/** Stated wherever a person or an office is recorded: a committee seat grants nothing in the application. */
export const NO_AUTHORITY =
  "Recording a person or an appointment here does not create a sign-in account, a role, a membership or any application permission.";

const typeLabel = (code: string) => (code === "SMC" ? "School Management Committee" : code === "PTA" ? "Parent-Teacher Association" : humanize(code));

const BODY_STATE: Record<string, { label: string; tone: "green" | "amber" | "grey" }> = {
  ACTIVE: { label: "Active", tone: "green" },
  INACTIVE: { label: "Inactive", tone: "amber" },
  RETIRED: { label: "Retired", tone: "grey" },
};
const APPT_STATE: Record<string, { label: string; tone: "green" | "grey" | "red" }> = {
  ACTIVE: { label: "Active", tone: "green" },
  ENDED: { label: "Ended", tone: "grey" },
  CANCELLED: { label: "Cancelled", tone: "red" },
};

const span = (from: string, to: string | null) => `${dayLabel(from)} – ${to ? dayLabel(to) : "open"}`;

/** A seat that is recorded active but has not started, or whose planned end has passed: shown, never changed here. */
function timing(row: CommitteeAppointment, today: string): string | null {
  if (row.status !== "ACTIVE") return null;
  if (row.effective_from > today) return "Starts later";
  if (row.effective_to && row.effective_to < today) return "Planned end date has passed";
  return null;
}

export function Committees() {
  const { orgId, schoolId, schoolName } = useSchoolCompliance();
  return (
    <div className="space-y-4">
      {schoolName && <p className="text-sm text-secondary">School: {schoolName}</p>}
      {/* Keyed so that nothing loaded or selected for one School survives a switch. */}
      <Register key={`${orgId}-${schoolId}`} />
    </div>
  );
}

function Register() {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const list = useResource(() => listCommittees(orgId, schoolId), `committees-${orgId}-${schoolId}`);
  const people = useResource(() => listCommitteePeople(orgId, schoolId), `committee-people-${orgId}-${schoolId}`);
  const [selected, setSelected] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const canManage = can("committee.manage");

  async function changed(message: string, open?: number | null) {
    setNotice(message);
    await Promise.all([list.reload(), people.reload()]);
    if (open !== undefined) setSelected(open);
  }

  return (
    <div className="space-y-5">
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={list.resource} onRetry={list.retry} label="Loading committees">
        {({ items }) => {
          const row = items.find((c) => c.id === selected);
          if (row) {
            return (
              <CommitteeDetail
                key={row.id}
                row={row}
                people={people.resource.state === "ready" ? people.resource.data.items : []}
                onBack={() => {
                  setNotice(null);
                  setSelected(null);
                }}
                onChanged={changed}
              />
            );
          }
          return (
            <>
              <Section
                title="Committees"
                actions={
                  canManage ? (
                    <Button variant="primary" onClick={() => { setNotice(null); setAdding(true); }}>
                      Add committee
                    </Button>
                  ) : undefined
                }
              >
                <div className="space-y-4">
                  <Notice>
                    The School’s committees and the people who hold office in them. Ended and cancelled appointments stay on
                    record. {NO_AUTHORITY}
                  </Notice>
                  {!canManage && <Notice>You can view committees. Changing them needs the committee management permission.</Notice>}
                  {items.length === 0 ? (
                    <EmptyState title="No committees recorded">
                      {canManage ? "Add the School’s committees, then appoint their members." : "No committee has been recorded for this School."}
                    </EmptyState>
                  ) : (
                    <DataTable
                      label="Committees"
                      rows={items}
                      rowKey={(c) => c.id}
                      columns={[
                        {
                          header: "Committee",
                          cell: (c) => (
                            <span className="text-left">
                              <span className="font-medium text-heading">{c.name}</span>
                              <span className="block text-xs text-secondary">{c.body_code}</span>
                            </span>
                          ),
                        },
                        { header: "Type", cell: (c) => typeLabel(c.body_type) },
                        { header: "Status", cell: (c) => <Badge tone={BODY_STATE[c.status]?.tone ?? "grey"}>{BODY_STATE[c.status]?.label ?? humanize(c.status)}</Badge> },
                        {
                          header: "Actions",
                          align: "right",
                          cell: (c) => (
                            <Button onClick={() => { setNotice(null); setSelected(c.id); }} aria-label={`View committee ${c.name}`}>
                              View
                            </Button>
                          ),
                        },
                      ]}
                    />
                  )}
                </div>
              </Section>
              <PeopleSection
                resource={people}
                canManage={canManage}
                onChanged={(m) => changed(m)}
              />
            </>
          );
        }}
      </ResourceView>
      {adding && (
        <CommitteeDialog
          onClose={() => setAdding(false)}
          onDone={(created) => {
            setAdding(false);
            void changed("Committee recorded. Appoint its members next.", created.id);
          }}
        />
      )}
    </div>
  );
}

type PeopleResource = ReturnType<typeof useResource<{ items: CommitteePerson[] }>>;

function PeopleSection({ resource, canManage, onChanged }: { resource: PeopleResource; canManage: boolean; onChanged: (m: string) => Promise<void> }) {
  const [adding, setAdding] = useState(false);
  return (
    <Section
      title="People on record"
      actions={canManage ? <Button onClick={() => setAdding(true)}>Add person</Button> : undefined}
    >
      <div className="space-y-4">
        <p className="text-sm text-secondary">
          Each person is recorded once and can hold offices in several committees. {NO_AUTHORITY}
        </p>
        <ResourceView resource={resource.resource} onRetry={resource.retry} label="Loading people">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState title="No people recorded">
                {canManage ? "Add a person before appointing them to a committee." : "No one has been recorded yet."}
              </EmptyState>
            ) : (
              <DataTable
                label="People on record"
                rows={items}
                rowKey={(p) => p.id}
                columns={[
                  { header: "Name", cell: (p) => <span className="font-medium text-heading">{p.full_name}</span> },
                  { header: "Kind", cell: (p) => (p.person_type === "EXTERNAL_PERSON" ? "External person" : "School staff member") },
                  { header: "Status", cell: (p) => (p.status === "ACTIVE" ? "Active" : humanize(p.status)) },
                  ...(canManage
                    ? [
                        { header: "Contact", cell: (p: CommitteePerson) => [p.contact_email, p.contact_phone].filter(Boolean).join(" · ") || "Not recorded" },
                      ]
                    : []),
                ]}
              />
            )
          }
        </ResourceView>
      </div>
      {adding && (
        <PersonDialog
          onClose={() => setAdding(false)}
          onDone={() => {
            setAdding(false);
            void onChanged("Person recorded.");
          }}
        />
      )}
    </Section>
  );
}

function CommitteeDialog({ row, onClose, onDone }: { row?: Committee; onClose: () => void; onDone: (c: Committee) => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [code, setCode] = useState("");
  const [name, setName] = useState(row?.name ?? "");
  const [type, setType] = useState<string>(COMMITTEE_TYPES[0]);
  const [description, setDescription] = useState(row?.description ?? "");
  const [status, setStatus] = useState(row?.status ?? "ACTIVE");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!name.trim()) p.name = "Enter the committee name.";
    if (!row && !code.trim()) p.code = "Enter a short code, for example SMC.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      row
        ? updateCommittee(orgId, schoolId, row.id, {
            expected_row_version: row.row_version,
            ...(name.trim() !== row.name ? { name: name.trim() } : {}),
            ...(description.trim() !== (row.description ?? "") ? { description: description.trim() || null } : {}),
            ...(status !== row.status ? { status } : {}),
          })
        : createCommittee(orgId, schoolId, { body_code: code.trim(), name: name.trim(), body_type: type, description: description.trim() || null }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog title={row ? "Edit committee" : "Add committee"} submitLabel={row ? "Save changes" : "Record committee"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      {row ? (
        <p className="text-sm text-secondary">The code and type are fixed once recorded. Setting a committee inactive or retired stops new appointments; its history stays.</p>
      ) : (
        <p className="text-sm text-secondary">The code and type cannot be changed afterwards.</p>
      )}
      {!row && (
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Committee code" error={errors.code} hint="Letters, digits and underscores, unique in this School.">
            {(props) => <Input {...props} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />}
          </FormField>
          <FormField label="Committee type">
            {(props) => (
              <Select {...props} value={type} onChange={(e) => setType(e.target.value)}>
                {COMMITTEE_TYPES.map((t) => (
                  <option key={t} value={t}>{typeLabel(t)}</option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
      )}
      <FormField label="Name" error={errors.name}>
        {(props) => <Input {...props} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <FormField label="Purpose" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />}
      </FormField>
      {row && (
        <FormField label="Status">
          {(props) => (
            <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
              {COMMITTEE_STATUSES.map((s) => (
                <option key={s} value={s}>{BODY_STATE[s].label}</option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <ActionError failure={failure} forbidden="You don’t have permission to manage committees." />
    </FormDialog>
  );
}

function PersonDialog({ onClose, onDone }: { onClose: () => void; onDone: (p: CommitteePerson) => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [kind, setKind] = useState("EXTERNAL_PERSON");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [notes, setNotes] = useState("");
  const [membership, setMembership] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  // Only people who may see staff memberships can link a staff member.
  const staff = useResource(() => listMembers(orgId), `committee-staff-${orgId}`);
  const linkable = staff.resource.state === "ready" ? staff.resource.data.filter((m) => m.membership_status === "ACTIVE") : [];

  async function submit() {
    const p: Record<string, string> = {};
    if (!name.trim()) p.name = "Enter the full name.";
    if (email.trim()) {
      const bad = emailError(email);
      if (bad) p.email = bad;
    }
    if (kind === "INSTITUTIONAL_MEMBER" && !membership) p.membership = "Choose the staff member.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const text = (v: string) => v.trim() || null;
    const result = await run(() =>
      createCommitteePerson(orgId, schoolId, {
        person_type: kind,
        full_name: name.trim(),
        membership_id: kind === "INSTITUTIONAL_MEMBER" ? Number(membership) : null,
        contact_email: text(email),
        contact_phone: text(phone),
        notes: text(notes),
      }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog title="Add person" submitLabel="Record person" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">{NO_AUTHORITY} Do not enter Aadhaar, PAN or bank details.</p>
      <FormField label="Kind of person">
        {(props) => (
          <Select {...props} value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="EXTERNAL_PERSON">External person (parent, community member, guest)</option>
            <option value="INSTITUTIONAL_MEMBER" disabled={linkable.length === 0}>School staff member</option>
          </Select>
        )}
      </FormField>
      {kind === "INSTITUTIONAL_MEMBER" && (
        <FormField label="Staff member" error={errors.membership} hint="Only records the link. It does not change that person’s access.">
          {(props) => (
            <Select {...props} value={membership} onChange={(e) => setMembership(e.target.value)}>
              <option value="">Choose…</option>
              {linkable.map((m) => (
                <option key={m.membership_id} value={m.membership_id}>{m.login_email ?? `Membership #${m.membership_id}`}</option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <FormField label="Full name" error={errors.name}>
        {(props) => <Input {...props} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Contact email" optional error={errors.email}>
          {(props) => <Input {...props} type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />}
        </FormField>
        <FormField label="Contact phone" optional>
          {(props) => <Input {...props} type="tel" maxLength={32} value={phone} onChange={(e) => setPhone(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Notes" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={300} value={notes} onChange={(e) => setNotes(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage committees." />
    </FormDialog>
  );
}

type Dialog = "edit" | "appoint" | null;

function CommitteeDetail({
  row,
  people,
  onBack,
  onChanged,
}: {
  row: Committee;
  people: CommitteePerson[];
  onBack: () => void;
  onChanged: (message: string, open?: number | null) => Promise<void>;
}) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [ending, setEnding] = useState<CommitteeAppointment | null>(null);
  const [docsFor, setDocsFor] = useState<number | null>(null);
  const [round, setRound] = useState(0);
  const manage = can("committee.manage");
  const active = row.status === "ACTIVE";
  const appointments = useResource(() => listCommitteeAppointments(orgId, schoolId, row.id), `committee-appointments-${orgId}-${schoolId}-${row.id}-${round}`);
  const today = todayAtInstitution();
  const nameOf = (id: number) => people.find((p) => p.id === id)?.full_name ?? `Person ${id}`;
  const reload = () => setRound((n) => n + 1);

  return (
    <div className="space-y-5">
      <Button onClick={onBack}>Back to committees</Button>
      <Section
        title={row.name}
        actions={
          <>
            {manage && <Button onClick={() => setDialog("edit")}>Edit</Button>}
            {manage && active && <Button variant="primary" onClick={() => setDialog("appoint")}>Appoint member</Button>}
          </>
        }
      >
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={BODY_STATE[row.status]?.tone ?? "grey"}>{BODY_STATE[row.status]?.label ?? humanize(row.status)}</Badge>
          </div>
          {!active && <Notice>{`This committee is ${row.status === "RETIRED" ? "retired" : "inactive"}. Its history stays visible; new appointments are not accepted.`}</Notice>}
          <Notice>{NO_AUTHORITY}</Notice>
          <DetailList
            items={[
              ["Code", row.body_code],
              ["Type", typeLabel(row.body_type)],
              ["Purpose", row.description],
            ]}
          />
        </div>
      </Section>

      <ResourceView resource={appointments.resource} onRetry={appointments.retry} label="Loading appointments">
        {({ items }) => {
          const current = items.filter((a) => a.status === "ACTIVE");
          const past = items.filter((a) => a.status !== "ACTIVE");
          const table = (rows: CommitteeAppointment[], label: string, historical: boolean) => (
            <DataTable
              label={label}
              rows={rows}
              rowKey={(a) => a.id}
              columns={[
                {
                  header: "Person",
                  cell: (a) => (
                    <span className="text-left">
                      <span className="font-medium text-heading">{nameOf(a.person_id)}</span>
                      {a.is_office_bearer && <span className="block text-xs text-secondary">Office bearer</span>}
                    </span>
                  ),
                },
                { header: "Designation", cell: (a) => a.designation },
                {
                  header: "Tenure",
                  cell: (a) => (
                    <span className="text-left">
                      {span(a.effective_from, a.effective_to)}
                      {a.tenure_label && <span className="block text-xs text-secondary">{a.tenure_label}</span>}
                      {timing(a, today) && <span className="block text-xs text-secondary">{timing(a, today)}</span>}
                    </span>
                  ),
                },
                { header: "Status", cell: (a) => <Badge tone={APPT_STATE[a.status]?.tone ?? "grey"}>{APPT_STATE[a.status]?.label ?? humanize(a.status)}</Badge> },
                ...(historical ? [{ header: "Ended because", cell: (a: CommitteeAppointment) => a.end_reason ?? "Not recorded" }] : []),
                {
                  header: "Actions",
                  align: "right",
                  cell: (a) => (
                    <span className="flex flex-wrap items-center justify-end gap-2">
                      {can("document.view") && (
                        <Button onClick={() => setDocsFor(a.id)} aria-label={`Documents for ${nameOf(a.person_id)}, ${a.designation}`}>
                          Documents
                        </Button>
                      )}
                      {manage && a.status === "ACTIVE" && (
                        <Button onClick={() => setEnding(a)} aria-label={`End appointment of ${nameOf(a.person_id)}, ${a.designation}`}>
                          End appointment
                        </Button>
                      )}
                    </span>
                  ),
                },
              ]}
            />
          );
          const docs = items.find((a) => a.id === docsFor);
          return (
            <>
              <Section title="Current and upcoming appointments">
                {current.length === 0 ? (
                  <EmptyState title="No current appointments">
                    {manage && active ? "Appoint the first member or office bearer." : "No one currently holds office in this committee."}
                  </EmptyState>
                ) : (
                  table(current, "Current appointments", false)
                )}
              </Section>
              {past.length > 0 && (
                <Section title="History" description="Ended and cancelled appointments. These are read-only records.">
                  {table(past, "Appointment history", true)}
                </Section>
              )}
              {docs && (
                <AppointmentDocuments
                  key={docs.id}
                  committee={row}
                  appointment={docs}
                  title={`${nameOf(docs.person_id)}, ${docs.designation}`}
                  canAttach={manage && can("document.view") && docs.status === "ACTIVE"}
                  onClose={() => setDocsFor(null)}
                />
              )}
            </>
          );
        }}
      </ResourceView>

      {dialog === "edit" && (
        <CommitteeDialog
          row={row}
          onClose={() => setDialog(null)}
          onDone={() => {
            setDialog(null);
            void onChanged("Committee updated.");
          }}
        />
      )}
      {dialog === "appoint" && (
        <AppointDialog
          committee={row}
          people={people}
          onClose={() => setDialog(null)}
          onDone={() => {
            setDialog(null);
            reload();
          }}
        />
      )}
      {ending && (
        <EndDialog
          committee={row}
          appointment={ending}
          who={nameOf(ending.person_id)}
          onClose={() => setEnding(null)}
          onDone={() => {
            setEnding(null);
            reload();
          }}
          onStale={() => {
            setEnding(null);
            reload();
          }}
        />
      )}
    </div>
  );
}

const DESIGNATIONS = ["Chairperson", "Vice Chairperson", "Secretary", "Joint Secretary", "Treasurer", "Convenor", "Member"];

function AppointDialog({ committee, people, onClose, onDone }: { committee: Committee; people: CommitteePerson[]; onClose: () => void; onDone: () => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const today = todayAtInstitution();
  const choices = people.filter((p) => p.status === "ACTIVE");
  const [personId, setPersonId] = useState("");
  const [designation, setDesignation] = useState("");
  const [bearer, setBearer] = useState(false);
  const [appointedOn, setAppointedOn] = useState(today);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState("");
  const [label, setLabel] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!personId) p.person = "Choose the person.";
    if (!designation.trim()) p.designation = "Enter the office or designation.";
    if (!appointedOn) p.appointedOn = "Enter the date of appointment.";
    if (!from) p.from = "Enter the start of the tenure.";
    if (to && from && to < from) p.to = "The end date cannot be before the start date.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      createCommitteeAppointment(orgId, schoolId, committee.id, {
        person_id: Number(personId),
        designation: designation.trim(),
        is_office_bearer: bearer,
        appointed_on: appointedOn,
        effective_from: from,
        effective_to: to || null,
        tenure_label: label.trim() || null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Appoint member" submitLabel="Record appointment" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">{`Appointing to ${committee.name}. ${NO_AUTHORITY}`}</p>
      <FormField label="Person" error={errors.person}>
        {(props) => (
          <Select {...props} value={personId} onChange={(e) => setPersonId(e.target.value)}>
            <option value="">Choose…</option>
            {choices.map((p) => (
              <option key={p.id} value={p.id}>{p.full_name}</option>
            ))}
          </Select>
        )}
      </FormField>
      {choices.length === 0 && <Notice>No one is on record yet. Add a person first.</Notice>}
      <FormField label="Office or designation" error={errors.designation} hint="Choose a suggestion or type your own.">
        {(props) => (
          <>
            <Input {...props} list="committee-designations" maxLength={100} value={designation} onChange={(e) => setDesignation(e.target.value)} />
            <datalist id="committee-designations">
              {DESIGNATIONS.map((d) => (<option key={d} value={d} />))}
            </datalist>
          </>
        )}
      </FormField>
      <Checkbox checked={bearer} onChange={(e) => setBearer(e.target.checked)}>Office bearer</Checkbox>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Appointed on" error={errors.appointedOn}>
          {(props) => <Input {...props} type="date" value={appointedOn} onChange={(e) => setAppointedOn(e.target.value)} />}
        </FormField>
        <FormField label="Tenure starts" error={errors.from}>
          {(props) => <Input {...props} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Tenure ends" optional error={errors.to} hint="Leave empty for an open tenure.">
          {(props) => <Input {...props} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
        <FormField label="Tenure label" optional>
          {(props) => <Input {...props} maxLength={80} placeholder="For example 2026–2028" value={label} onChange={(e) => setLabel(e.target.value)} />}
        </FormField>
      </div>
      <ActionError failure={failure} forbidden="You don’t have permission to manage committees." />
    </FormDialog>
  );
}

function EndDialog({
  committee,
  appointment,
  who,
  onClose,
  onDone,
  onStale,
}: {
  committee: Committee;
  appointment: CommitteeAppointment;
  who: string;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [date, setDate] = useState(todayAtInstitution());
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!date) p.date = "Enter the last day of the tenure.";
    else if (date < appointment.effective_from) p.date = "The last day cannot be before the appointment started.";
    if (!reason.trim()) p.reason = "Say why the appointment is ending.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      endCommitteeAppointment(orgId, schoolId, committee.id, appointment.id, {
        expected_row_version: appointment.row_version,
        effective_to: date,
        end_reason: reason.trim(),
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="End appointment" submitLabel="End appointment" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        {`${who}, ${appointment.designation}. Ending an appointment keeps the record and its documents; it is not deleted and cannot be reopened.`}
      </p>
      <FormField label="Last day of tenure" error={errors.date}>
        {(props) => <Input {...props} type="date" min={appointment.effective_from} value={date} onChange={(e) => setDate(e.target.value)} />}
      </FormField>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Input {...props} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage committees." onReload={onStale} />
    </FormDialog>
  );
}

function AppointmentDocuments({
  committee,
  appointment,
  title,
  canAttach,
  onClose,
}: {
  committee: Committee;
  appointment: CommitteeAppointment;
  title: string;
  canAttach: boolean;
  onClose: () => void;
}) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [attaching, setAttaching] = useState(false);
  const [round, setRound] = useState(0);
  const links = useResource(
    () => listAppointmentDocuments(orgId, schoolId, committee.id, appointment.id),
    `appointment-documents-${orgId}-${schoolId}-${appointment.id}-${round}`,
  );
  const titles = useResource(() => listSchoolDocuments(orgId, schoolId), `appointment-titles-${orgId}-${schoolId}`);
  const download = useAction();
  const known = new Map((titles.resource.state === "ready" ? titles.resource.data.items : []).map((i) => [i.document.id, i.document]));
  const titleOf = (documentId: number, t?: string | null) => t ?? known.get(documentId)?.title ?? `Document ${documentId}`;

  async function fetchFile(documentId: number, versionId: number | undefined) {
    const result = await download.run(() => downloadSchoolDocument(orgId, schoolId, documentId, versionId));
    if (result?.ok) saveFile(result.data.blob, result.data.filename);
  }

  return (
    <Section
      title={`Supporting documents: ${title}`}
      actions={
        <>
          {canAttach && <Button onClick={() => setAttaching(true)}>Attach document</Button>}
          <Button onClick={onClose}>Close documents</Button>
        </>
      }
    >
      <div className="space-y-3">
        <ActionError failure={download.failure} forbidden="You do not have permission to download this file." />
        <ResourceView resource={links.resource} onRetry={links.retry} label="Loading documents">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState title="No documents attached">
                {canAttach ? "Attach the appointment letter or resolution from the School’s compliance documents." : "No document has been attached to this appointment."}
              </EmptyState>
            ) : (
              <DataTable
                label="Appointment documents"
                rows={items}
                rowKey={(l) => l.id}
                columns={[
                  {
                    header: "Document",
                    cell: (l) => <DocumentName orgId={orgId} schoolId={schoolId} documentId={l.document_id} title={l.document_title ?? known.get(l.document_id)?.title} />,
                  },
                  {
                    header: "Version",
                    cell: (l) => {
                      const doc = known.get(l.document_id);
                      if (!doc) return "Attached version";
                      return l.document_version_id === null || doc.current_version_id === l.document_version_id ? "Current version" : "An earlier version";
                    },
                  },
                  { header: "Role", cell: (l) => humanize(l.link_role) },
                  { header: "Attached", nowrap: true, cell: (l) => formatDate(l.created_at) },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (l) =>
                      can("document.download") ? (
                        <Button
                          disabled={download.pending}
                          aria-label={`Download ${titleOf(l.document_id, l.document_title)}`}
                          onClick={() => void fetchFile(l.document_id, l.document_version_id ?? undefined)}
                        >
                          Download
                        </Button>
                      ) : (
                        <span className="text-xs text-secondary">Download not permitted</span>
                      ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </div>
      {attaching && (
        <EvidencePicker
          roles={APPOINTMENT_ROLES}
          intro="Choose one of this School’s active documents. An attached document stays on the appointment’s record."
          attach={(choice) => attachAppointmentDocument(orgId, schoolId, committee.id, appointment.id, choice)}
          onDone={() => {
            setAttaching(false);
            setRound((n) => n + 1);
          }}
          onClose={() => setAttaching(false)}
        />
      )}
    </Section>
  );
}
