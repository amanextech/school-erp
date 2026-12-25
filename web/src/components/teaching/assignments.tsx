"use client";

/**
 * Teaching assignments (RBAC-014-R2 S8). States, staff eligibility, overlaps and dates are
 * decided by the server; nothing is deleted, so ended and cancelled rows stay visible.
 */

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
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
  cancelTeachingAssignment,
  createTeachingAssignment,
  endTeachingAssignment,
  listTeachingAssignments,
  listTeachingStaff,
  recordTeachingHistory,
  getWorkContact,
  setWorkContact,
  type Responsibility,
  type TeachingAssignment,
  type TeachingStaff,
} from "@/lib/api/teaching";
import { formatDate } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import {
  ReasonDialog,
  StateBadge,
  loadAcademics,
  placeName,
  responsibilityLabel,
  subjectLabel,
  yearLabel,
  type Academics,
} from "./shared";

type Open =
  | { kind: "create" | "history" }
  | { kind: "end" | "cancel" | "contact"; row: TeachingAssignment }
  | null;

export function TeachingAssignments({
  organizationId,
  schoolId,
  membershipId,
  onChanged,
}: {
  organizationId: number;
  schoolId: number;
  /** Given on a person's page: only their assignments. */
  membershipId?: number;
  onChanged?: () => void;
}) {
  const { can, membership } = useAccess(organizationId);
  const canManage = can("teaching_assignment.manage", schoolId);
  const canList = canManage || can("teaching_assignment.view", schoolId);
  const [includeClosed, setIncludeClosed] = useState(true);
  const [yearId, setYearId] = useState("");
  const [open, setOpen] = useState<Open>(null);
  const [message, setMessage] = useState("");

  const data = useResource(async () => {
    const [rows, academics, staff] = await Promise.all([
      listTeachingAssignments(organizationId, schoolId, {
        membershipId,
        academicYearId: yearId ? Number(yearId) : undefined,
        includeClosed,
        limit: 200,
      }),
      loadAcademics(organizationId, schoolId, can("academic.view", schoolId)),
      canManage ? listTeachingStaff(organizationId, schoolId) : Promise.resolve(null),
    ]);
    if (!rows.ok) return rows;
    return {
      ok: true as const,
      data: { ...rows.data, academics, staff: staff?.ok ? staff.data.items : ([] as TeachingStaff[]) },
    };
  }, `teaching-${organizationId}-${schoolId}-${membershipId ?? "all"}-${yearId}-${includeClosed}-${canList}`);

  if (!canList) {
    return (
      <Section title="Teaching assignments">
        <EmptyState title="Not available to your account">Viewing teaching assignments needs a teaching permission at this School.</EmptyState>
      </Section>
    );
  }

  const done = (text: string) => {
    setOpen(null);
    setMessage(text);
    void data.reload();
    onChanged?.();
  };
  const own = membership?.membership_id;

  return (
    <Section
      title="Teaching assignments"
      description="A current assignment gives its teacher read-only access to that class’s routine records. It never gives editing or sensitive access."
      actions={
        canManage && membershipId !== own ? (
          <span className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={() => setOpen({ kind: "create" })}>
              New assignment
            </Button>
            <Button onClick={() => setOpen({ kind: "history" })}>Record past teaching</Button>
          </span>
        ) : undefined
      }
    >
      {message && <Notice tone="success">{message}</Notice>}
      <ResourceView resource={data.resource} onRetry={data.retry} label="Loading teaching assignments">
        {({ items, total, academics, staff }) => (
          <div className="space-y-3">
            <div className="flex flex-wrap items-end gap-4">
              {academics.years.length > 0 && (
                <FormField label="Academic year">
                  {(props) => (
                    <Select {...props} value={yearId} onChange={(e) => setYearId(e.target.value)}>
                      <option value="">All years</option>
                      {academics.years.map((y) => (
                        <option key={y.id} value={y.id}>
                          {y.name}
                        </option>
                      ))}
                    </Select>
                  )}
                </FormField>
              )}
              <Checkbox checked={includeClosed} onChange={(e) => setIncludeClosed(e.target.checked)}>
                Include ended and cancelled
              </Checkbox>
            </div>
            {!academics.readable && (
              <Notice>Class, section and subject names need permission to view the academic structure; numbers are shown instead.</Notice>
            )}
            {items.length === 0 ? (
              <EmptyState title="No teaching assignments" />
            ) : (
              <DataTable
                label="Teaching assignments"
                cardsBelow="xl"
                rows={items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Teacher",
                    cell: (row) => (
                      <span>
                        {row.teacher_name}
                        {!row.staff_active && <span className="block text-xs text-secondary">Not current School staff</span>}
                      </span>
                    ),
                  },
                  { header: "Responsibility", cell: (row) => responsibilityLabel(row.responsibility) },
                  { header: "Year", cell: (row) => yearLabel(academics, row.academic_year_id) },
                  { header: "Class", cell: (row) => placeName(academics, row.academic_year_id, row.class_id, row.section_id) },
                  { header: "Subject", cell: (row) => subjectLabel(academics, row.subject_id) },
                  { header: "Period", cell: (row) => `${formatDate(row.starts_on)} – ${formatDate(row.ends_on)}` },
                  { header: "State", cell: (row) => <StateBadge state={row.state} /> },
                  { header: "Reason", cell: (row) => row.end_reason ?? row.reason },
                  {
                    header: "Actions",
                    cell: (row) => {
                      if (!canManage) return "—";
                      const label = `${row.teacher_name} ${responsibilityLabel(row.responsibility)}`;
                      return (
                        <span className="flex flex-wrap gap-2">
                          {row.state === "CURRENT" && (
                            <Button variant="subtle" aria-label={`End ${label}`} onClick={() => setOpen({ kind: "end", row })}>
                              End
                            </Button>
                          )}
                          {row.state === "SCHEDULED" && (
                            <Button variant="subtle" aria-label={`Cancel ${label}`} onClick={() => setOpen({ kind: "cancel", row })}>
                              Cancel assignment
                            </Button>
                          )}
                          {row.membership_id !== null && row.staff_active && (
                            <Button variant="subtle" aria-label={`Work contact for ${row.teacher_name}`} onClick={() => setOpen({ kind: "contact", row })}>
                              Work contact
                            </Button>
                          )}
                        </span>
                      );
                    },
                  },
                ]}
              />
            )}
            {total > items.length && (
              <p className="text-xs text-secondary">
                Showing {items.length} of {total} assignments. Choose a year to narrow the list.
              </p>
            )}
            {(open?.kind === "create" || open?.kind === "history") && (
              <AssignmentDialog
                organizationId={organizationId}
                schoolId={schoolId}
                past={open.kind === "history"}
                membershipId={membershipId}
                staff={staff.filter((s) => s.membership_id !== own)}
                academics={academics}
                onClose={() => setOpen(null)}
                onDone={() => done(open.kind === "history" ? "Past teaching recorded." : "Assignment created.")}
              />
            )}
          </div>
        )}
      </ResourceView>
      {(open?.kind === "end" || open?.kind === "cancel") && (
        <ReasonDialog
          title={open.kind === "end" ? "End this assignment?" : "Cancel this assignment?"}
          confirmLabel={open.kind === "end" ? "End assignment" : "Cancel assignment"}
          action={(reason) =>
            (open.kind === "end" ? endTeachingAssignment : cancelTeachingAssignment)(organizationId, schoolId, open.row.id, {
              expected_row_version: open.row.row_version,
              reason,
            })
          }
          onClose={() => setOpen(null)}
          onDone={() => done(open.kind === "end" ? "Assignment ended." : "Assignment cancelled.")}
        >
          <strong>{open.row.teacher_name}</strong> will {open.kind === "end" ? "no longer have" : "not receive"} access through this
          assignment. The record is kept.
        </ReasonDialog>
      )}
      {open?.kind === "contact" && open.row.membership_id !== null && (
        <WorkContactDialog
          organizationId={organizationId}
          schoolId={schoolId}
          membershipId={open.row.membership_id}
          name={open.row.teacher_name}
          onClose={() => setOpen(null)}
          onDone={() => done("Work contact saved.")}
        />
      )}
    </Section>
  );
}

function AssignmentDialog({
  organizationId,
  schoolId,
  past,
  membershipId,
  staff,
  academics,
  onDone,
  onClose,
}: {
  organizationId: number;
  schoolId: number;
  past: boolean;
  membershipId?: number;
  staff: TeachingStaff[];
  academics: Academics;
  onDone: () => void;
  onClose: () => void;
}) {
  const statuses = past ? ["ACTIVE", "CLOSED", "ARCHIVED"] : ["ACTIVE", "PLANNED", "DRAFT"];
  const years = academics.years.filter((y) => y.academic_config_id && statuses.includes(y.status));
  const [form, setForm] = useState({
    member: membershipId ? String(membershipId) : "",
    name: "",
    year: "",
    responsibility: "CLASS_TEACHER" as Responsibility,
    klass: "",
    section: "",
    subject: "",
    from: "",
    to: "",
    reason: "",
  });
  const set = (changes: Partial<typeof form>) => setForm((current) => ({ ...current, ...changes }));
  const [problem, setProblem] = useState("");
  const { pending, failure, run } = useAction();

  const year = years.find((y) => y.id === Number(form.year));
  const config = year?.academic_config_id ? academics.configs.get(year.academic_config_id) : undefined;
  const sections = (config?.sections ?? []).filter((s) => s.class_id === Number(form.klass));
  const subjectTeacher = form.responsibility === "SUBJECT_TEACHER";
  const person = staff.find((s) => s.membership_id === Number(form.member));
  const needsName = past ? !form.member : !!person && !person.teacher_name;

  async function submit() {
    const missing =
      (!past && !form.member && "Choose a staff member.") ||
      (needsName && !form.name.trim() && "Give the teacher’s name.") ||
      (!year && "Choose an academic year.") ||
      (!form.klass && "Choose a class.") ||
      (subjectTeacher && !form.subject && "Choose a subject.") ||
      (past && (!form.from || !form.to) && "Past teaching needs both dates.") ||
      (!form.reason.trim() && "Give a reason.") ||
      "";
    setProblem(missing);
    if (missing) return;
    const common = {
      academic_year_id: Number(form.year),
      responsibility: form.responsibility,
      class_id: Number(form.klass),
      section_id: form.section ? Number(form.section) : null,
      subject_id: subjectTeacher ? Number(form.subject) : null,
      teacher_name: needsName ? form.name.trim() : null,
      reason: form.reason.trim(),
    };
    const result = await run(() =>
      past
        ? recordTeachingHistory(organizationId, schoolId, {
            ...common,
            membership_id: form.member ? Number(form.member) : null,
            starts_on: form.from,
            ends_on: form.to,
          })
        : createTeachingAssignment(organizationId, schoolId, {
            ...common,
            membership_id: Number(form.member),
            starts_on: form.from || null,
            ends_on: form.to || null,
          }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog
      title={past ? "Record past teaching" : "New teaching assignment"}
      submitLabel={past ? "Record" : "Create assignment"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      {!academics.readable && (
        <Notice tone="warning">
          Choosing a class needs permission to view the academic structure of this School. Ask for academic view access.
        </Notice>
      )}
      {!membershipId && (
        <FormField label="Staff member" optional={past}>
          {(props) => (
            <Select {...props} value={form.member} onChange={(e) => set({ member: e.target.value })}>
              <option value="">{past ? "No account (name only)" : "Choose a staff member"}</option>
              {staff.map((s) => (
                <option key={s.membership_id} value={s.membership_id}>
                  {s.teacher_name ?? `Member ${s.membership_id}`}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      {needsName && (
        <FormField label="Teacher’s name">
          {(props) => <Input {...props} maxLength={201} value={form.name} onChange={(e) => set({ name: e.target.value })} />}
        </FormField>
      )}
      <FormField label="Responsibility">
        {(props) => (
          <Select {...props} value={form.responsibility} onChange={(e) => set({ responsibility: e.target.value as Responsibility })}>
            <option value="CLASS_TEACHER">Class teacher</option>
            <option value="SUBJECT_TEACHER">Subject teacher</option>
          </Select>
        )}
      </FormField>
      <FormField label="Academic year">
        {(props) => (
          <Select {...props} value={form.year} onChange={(e) => set({ year: e.target.value, klass: "", section: "" })}>
            <option value="">Choose a year</option>
            {years.map((y) => (
              <option key={y.id} value={y.id}>
                {y.name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Class">
        {(props) => (
          <Select {...props} value={form.klass} onChange={(e) => set({ klass: e.target.value, section: "" })}>
            <option value="">Choose a class</option>
            {(config?.classes ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Section" optional hint="Leave empty for the whole class.">
        {(props) => (
          <Select {...props} value={form.section} onChange={(e) => set({ section: e.target.value })}>
            <option value="">Whole class</option>
            {sections.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      {subjectTeacher && (
        <FormField label="Subject">
          {(props) => (
            <Select {...props} value={form.subject} onChange={(e) => set({ subject: e.target.value })}>
              <option value="">Choose a subject</option>
              {academics.subjects.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <FormField label="From" optional={!past} hint={past ? undefined : "Empty: today, or the start of the year."}>
        {(props) => <Input {...props} type="date" value={form.from} onChange={(e) => set({ from: e.target.value })} />}
      </FormField>
      <FormField label="Until" optional={!past} hint={past ? undefined : "Empty: the end of the year."}>
        {(props) => <Input {...props} type="date" value={form.to} onChange={(e) => set({ to: e.target.value })} />}
      </FormField>
      <FormField label="Reason">
        {(props) => <Textarea {...props} maxLength={500} value={form.reason} onChange={(e) => set({ reason: e.target.value })} />}
      </FormField>
      {problem && <Notice tone="error">{problem}</Notice>}
      <ActionError failure={failure} />
    </FormDialog>
  );
}

type WorkContactProps = {
  organizationId: number;
  schoolId: number;
  membershipId: number;
  name: string;
  onDone: () => void;
  onClose: () => void;
};

/** The form opens only once the recorded values are known, so saving cannot silently clear one. */
function WorkContactDialog(props: WorkContactProps) {
  const current = useResource(
    () => getWorkContact(props.organizationId, props.schoolId, props.membershipId),
    `work-contact-${props.organizationId}-${props.schoolId}-${props.membershipId}`,
  );
  if (current.resource.state === "ready") {
    return <WorkContactForm {...props} recorded={current.resource.data} />;
  }
  return (
    <FormDialog title={`Work contact: ${props.name}`} submitLabel="Save contact" pending onSubmit={() => {}} onClose={props.onClose}>
      <ResourceView resource={current.resource} onRetry={current.retry} label="Loading the recorded contact">
        {() => null}
      </ResourceView>
    </FormDialog>
  );
}

function WorkContactForm({
  organizationId,
  schoolId,
  membershipId,
  name,
  onDone,
  onClose,
  recorded,
}: WorkContactProps & { recorded: { work_email: string | null; work_phone: string | null } }) {
  const [email, setEmail] = useState(recorded.work_email ?? "");
  const [phone, setPhone] = useState(recorded.work_phone ?? "");
  const { pending, failure, run } = useAction();

  async function submit() {
    const result = await run(() =>
      setWorkContact(organizationId, schoolId, membershipId, {
        work_email: email.trim() || null,
        work_phone: phone.trim() || null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Work contact: ${name}`} submitLabel="Save contact" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Shown to other teachers of the same classes. Saving replaces both values; an empty field removes it.
      </p>
      <FormField label="Work email" optional>
        {(props) => <Input {...props} type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />}
      </FormField>
      <FormField label="Work phone" optional>
        {(props) => <Input {...props} type="tel" maxLength={32} value={phone} onChange={(e) => setPhone(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} />
    </FormDialog>
  );
}
