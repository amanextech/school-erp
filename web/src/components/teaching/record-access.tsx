"use client";

/** Extra or restricted record access for one person (RBAC-014-R2 S5). The server decides authority. */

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
import { searchStudents, type StudentSearchPage } from "@/lib/api/students";
import {
  grantRecordAccess,
  listRecordAccess,
  listTeachingStaff,
  revokeRecordAccess,
  type RecordAccess,
  type RecordAccessIn,
  type TeachingStaff,
} from "@/lib/api/teaching";
import { formatDate } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { ReasonDialog, StateBadge, loadAcademics, placeName, yearLabel, type Academics } from "./shared";

export function RecordAccessPanel({
  organizationId,
  schoolId,
  membershipId,
  onChanged,
}: {
  organizationId: number;
  schoolId: number;
  membershipId?: number;
  onChanged?: () => void;
}) {
  const { can, membership } = useAccess(organizationId);
  const canGovern = can("role.manage", schoolId);
  const [includeRevoked, setIncludeRevoked] = useState(true);
  const [adding, setAdding] = useState(false);
  const [revoking, setRevoking] = useState<RecordAccess | null>(null);
  const [message, setMessage] = useState("");
  const own = membership?.membership_id;

  const data = useResource(async () => {
    if (!canGovern) return { ok: true as const, data: null };
    const [rows, academics, staff] = await Promise.all([
      listRecordAccess(organizationId, schoolId, { membershipId, includeRevoked }),
      loadAcademics(organizationId, schoolId, can("academic.view", schoolId)),
      can("teaching_assignment.manage", schoolId) ? listTeachingStaff(organizationId, schoolId) : Promise.resolve(null),
    ]);
    if (!rows.ok) return rows;
    return {
      ok: true as const,
      data: { items: rows.data.items, academics, staff: staff?.ok ? staff.data.items : ([] as TeachingStaff[]) },
    };
  }, `record-access-${organizationId}-${schoolId}-${membershipId ?? "all"}-${includeRevoked}-${canGovern}`);

  if (!canGovern) return null;

  const done = (text: string) => {
    setAdding(false);
    setRevoking(null);
    setMessage(text);
    void data.reload();
    onChanged?.();
  };

  return (
    <Section
      title="Record access exceptions"
      description="Additional viewing of a class, section or student, or a restriction that overrides every other source for that record. Affects the named person only."
      actions={
        membershipId !== own ? (
          <Button variant="primary" onClick={() => setAdding(true)} disabled={data.resource.state !== "ready"}>
            Add exception
          </Button>
        ) : undefined
      }
    >
      {message && <Notice tone="success">{message}</Notice>}
      <Checkbox checked={includeRevoked} onChange={(e) => setIncludeRevoked(e.target.checked)}>
        Include revoked
      </Checkbox>
      <ResourceView resource={data.resource} onRetry={data.retry} label="Loading record access">
        {(loaded) => {
          if (!loaded) return null;
          const { items, academics, staff } = loaded;
          const who = (id: number) => staff.find((s) => s.membership_id === id)?.teacher_name ?? `Member ${id}`;
          return (
            <>
              {items.length === 0 ? (
                <EmptyState title="No record access exceptions" />
              ) : (
                <DataTable
                  label="Record access exceptions"
                  cardsBelow="xl"
                  rows={items}
                  rowKey={(row) => row.id}
                  columns={[
                    ...(membershipId ? [] : [{ header: "Person", cell: (row: RecordAccess) => who(row.membership_id) }]),
                    {
                      header: "Effect",
                      cell: (row) => <Badge tone={row.effect === "DENY" ? "red" : "green"}>{row.effect === "DENY" ? "Restricted" : "Additional viewing"}</Badge>,
                    },
                    {
                      header: "Record",
                      cell: (row) =>
                        row.target_kind === "STUDENT"
                          ? `Student #${row.student_id}`
                          : `${placeName(academics, row.academic_year_id, row.class_id, row.section_id)} (${yearLabel(academics, row.academic_year_id)})`,
                    },
                    {
                      header: "Period",
                      cell: (row) => `${formatDate(row.starts_on)} – ${row.ends_on ? formatDate(row.ends_on) : "No end"}`,
                    },
                    { header: "State", cell: (row) => <StateBadge state={row.state} /> },
                    { header: "Reason", cell: (row) => row.revoke_reason ?? row.reason },
                    {
                      header: "Action",
                      cell: (row) =>
                        row.state === "REVOKED" || row.state === "EXPIRED" || row.membership_id === own ? (
                          "—"
                        ) : (
                          <Button variant="subtle" aria-label={`Revoke exception ${row.id}`} onClick={() => setRevoking(row)}>
                            Revoke
                          </Button>
                        ),
                    },
                  ]}
                />
              )}
              {adding && (
                <ExceptionDialog
                  organizationId={organizationId}
                  schoolId={schoolId}
                  membershipId={membershipId}
                  staff={staff.filter((s) => s.membership_id !== own)}
                  academics={academics}
                  onClose={() => setAdding(false)}
                  onDone={() => done("Record access saved.")}
                />
              )}
            </>
          );
        }}
      </ResourceView>
      {revoking && (
        <ReasonDialog
          title="Revoke this exception?"
          confirmLabel="Revoke exception"
          action={(reason) =>
            revokeRecordAccess(organizationId, schoolId, revoking.id, {
              expected_row_version: revoking.row_version,
              reason,
            })
          }
          onClose={() => setRevoking(null)}
          onDone={() => done("Record access revoked.")}
        >
          {revoking.effect === "DENY"
            ? "The restriction is lifted and the person’s other access applies again."
            : "The additional viewing ends on the person’s next request."}{" "}
          The record is kept.
        </ReasonDialog>
      )}
    </Section>
  );
}

function ExceptionDialog({
  organizationId,
  schoolId,
  membershipId,
  staff,
  academics,
  onDone,
  onClose,
}: {
  organizationId: number;
  schoolId: number;
  membershipId?: number;
  staff: TeachingStaff[];
  academics: Academics;
  onDone: () => void;
  onClose: () => void;
}) {
  const { can } = useAccess(organizationId);
  const [form, setForm] = useState({
    member: membershipId ? String(membershipId) : "",
    effect: "ALLOW" as "ALLOW" | "DENY",
    kind: "SECTION" as RecordAccessIn["target_kind"],
    year: "",
    klass: "",
    section: "",
    student: "",
    from: "",
    to: "",
    reason: "",
  });
  const set = (changes: Partial<typeof form>) => setForm((current) => ({ ...current, ...changes }));
  const [problem, setProblem] = useState("");
  const { pending, failure, run } = useAction();

  // Additional viewing is for the active year only; the server refuses other years.
  const years = academics.years.filter((y) => y.academic_config_id && y.status === "ACTIVE");
  const year = years.find((y) => y.id === Number(form.year));
  const config = year?.academic_config_id ? academics.configs.get(year.academic_config_id) : undefined;
  const byStudent = form.kind === "STUDENT";

  const students = useResource<StudentSearchPage | null>(async () => {
    if (!byStudent || !can("student.view", schoolId)) return { ok: true as const, data: null };
    return searchStudents(organizationId, schoolId, { record_status: "ACTIVE" }, 100, 0);
  }, `exception-students-${organizationId}-${schoolId}-${byStudent}`);
  const hits = students.resource.state === "ready" ? students.resource.data?.items : undefined;

  async function submit() {
    const missing =
      (!form.member && "Choose a staff member.") ||
      (byStudent && !form.student && "Choose a student.") ||
      (byStudent && form.effect === "ALLOW" && !form.to && "Access to one student needs a last day.") ||
      (!byStudent && (!year || !form.klass) && "Choose the academic year and class.") ||
      (form.kind === "SECTION" && !form.section && "Choose a section.") ||
      (!form.reason.trim() && "Give a reason.") ||
      "";
    setProblem(missing);
    if (missing) return;
    const result = await run(() =>
      grantRecordAccess(organizationId, schoolId, {
        membership_id: Number(form.member),
        effect: form.effect,
        target_kind: form.kind,
        academic_year_id: byStudent ? null : Number(form.year),
        class_id: byStudent ? null : Number(form.klass),
        section_id: form.kind === "SECTION" ? Number(form.section) : null,
        student_id: byStudent ? Number(form.student) : null,
        starts_on: form.from || null,
        ends_on: form.to || null,
        reason: form.reason.trim(),
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Add a record access exception" submitLabel="Save exception" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      {!membershipId && (
        <FormField label="Staff member">
          {(props) => (
            <Select {...props} value={form.member} onChange={(e) => set({ member: e.target.value })}>
              <option value="">Choose a staff member</option>
              {staff.map((s) => (
                <option key={s.membership_id} value={s.membership_id}>
                  {s.teacher_name ?? `Member ${s.membership_id}`}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <FormField label="Effect">
        {(props) => (
          <Select {...props} value={form.effect} onChange={(e) => set({ effect: e.target.value as "ALLOW" | "DENY" })}>
            <option value="ALLOW">Additional viewing</option>
            <option value="DENY">Restrict access</option>
          </Select>
        )}
      </FormField>
      {form.effect === "DENY" && (
        <Notice tone="warning">
          A restricted person also loses School-wide reports, exports and lists that cannot leave out this record.
        </Notice>
      )}
      <FormField label="Record type">
        {(props) => (
          <Select {...props} value={form.kind} onChange={(e) => set({ kind: e.target.value as RecordAccessIn["target_kind"] })}>
            <option value="CLASS">Class</option>
            <option value="SECTION">Section</option>
            <option value="STUDENT">Student</option>
          </Select>
        )}
      </FormField>
      {byStudent ? (
        hits ? (
          <FormField label="Student" hint="The first 100 students by name.">
            {(props) => (
              <Select {...props} value={form.student} onChange={(e) => set({ student: e.target.value })}>
                <option value="">Choose a student</option>
                {hits.map((s) => (
                  <option key={s.student_id} value={s.student_id}>
                    {s.full_name}
                    {s.admission_no ? ` (${s.admission_no})` : ""}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        ) : (
          <FormField label="Student record number">
            {(props) => <Input {...props} inputMode="numeric" value={form.student} onChange={(e) => set({ student: e.target.value.replace(/\D/g, "") })} />}
          </FormField>
        )
      ) : (
        <>
          <FormField label="Academic year">
            {(props) => (
              <Select {...props} value={form.year} onChange={(e) => set({ year: e.target.value, klass: "", section: "" })}>
                <option value="">Choose the active year</option>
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
          {form.kind === "SECTION" && (
            <FormField label="Section">
              {(props) => (
                <Select {...props} value={form.section} onChange={(e) => set({ section: e.target.value })}>
                  <option value="">Choose a section</option>
                  {(config?.sections ?? [])
                    .filter((s) => s.class_id === Number(form.klass))
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                </Select>
              )}
            </FormField>
          )}
        </>
      )}
      <FormField label="From" optional hint="Empty: today.">
        {(props) => <Input {...props} type="date" value={form.from} onChange={(e) => set({ from: e.target.value })} />}
      </FormField>
      <FormField label="Last day" optional={!(byStudent && form.effect === "ALLOW")}>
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
