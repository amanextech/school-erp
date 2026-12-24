"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, DetailList, EmptyState, FormDialog, FormField, Input, linkClass, Notice, Section, Select, Textarea, type BadgeTone } from "@/design-system";
import { getConfig, listYears, type AcademicYear, type ConfigDetail } from "@/lib/api/academics";
import type { ApiResult } from "@/lib/api/client";
import {
  CAPACITY_SCOPES,
  type CapacityResolution,
  approveCapacityPlan,
  createCapacityPlan,
  listCapacityPlans,
  rejectCapacityPlan,
  resolveCapacity,
  retireCapacityPlan,
  reviseCapacityPlan,
  submitCapacityPlan,
  updateCapacityPlan,
  type CapacityPlan,
  type CapacityScope,
  type CapacityStatus,
} from "@/lib/api/academic-planning";
import { listSchoolCampuses, type Campus } from "@/lib/api/organizations";
import { formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { scopeName } from "./config-picker";

/** A server advisory is a small object of facts: shown as "name: value" pairs, never as raw JSON. */
function advisoryText(value: unknown): string {
  if (value === null || typeof value !== "object") return String(value);
  return Object.entries(value as Record<string, unknown>)
    .filter(([, v]) => v !== null && v !== undefined)
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "boolean" ? (v ? "yes" : "no") : String(v)}`)
    .join("; ");
}

const FORBIDDEN = "You do not have permission to manage capacity plans for this School.";
const STATE: Record<CapacityStatus, [BadgeTone, string]> = {
  DRAFT: ["amber", "Draft"],
  PENDING_APPROVAL: ["blue", "Awaiting approval"],
  APPROVED: ["green", "Approved"],
  REJECTED: ["grey", "Rejected"],
  SUPERSEDED: ["grey", "Superseded"],
  RETIRED: ["grey", "Retired"],
};
const SCOPE: Record<CapacityScope, string> = { SCHOOL: "Whole School", CLASS: "A class", STREAM: "A stream", SECTION: "A section" };

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
  canApprove: boolean;
}

export function CapacityPlans({ organizationId, schoolId, canManage, canApprove }: Props) {
  const years = useResource(() => listYears(organizationId, schoolId, 100, 0), `cap-years-${organizationId}-${schoolId}`);
  const [yearId, setYearId] = useState<number | null>(null);
  return (
    <div className="space-y-4">
      <Notice>
        A capacity plan states how many students a class, stream or section is planned to hold in an academic year, optionally at one Campus. It does not
        enrol, reserve a seat for or move any student, and approved plans are kept as history.
      </Notice>
      <ResourceView resource={years.resource} onRetry={years.retry} label="Loading academic years">
        {(page) => {
          if (page.items.length === 0) return <EmptyState title="No academic year yet">Create an academic year under Academic years first.</EmptyState>;
          const year = page.items.find((y) => y.id === yearId) ?? page.items.find((y) => y.status === "ACTIVE") ?? page.items[0];
          return (
            <div className="space-y-4">
              <FormField label="Academic year">
                {(p) => (
                  <Select {...p} value={String(year.id)} onChange={(e) => setYearId(Number(e.target.value))}>
                    {page.items.map((y) => (
                      <option key={y.id} value={y.id}>{`${y.name} (${y.status.toLowerCase()})`}</option>
                    ))}
                  </Select>
                )}
              </FormField>
              <div key={year.id}>
                <YearPlans organizationId={organizationId} schoolId={schoolId} year={year} canManage={canManage} canApprove={canApprove} />
              </div>
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}

type Dialog =
  | { kind: "create" }
  | { kind: "edit"; row: CapacityPlan }
  | { kind: "revise"; row: CapacityPlan }
  | { kind: "retire"; row: CapacityPlan }
  | { kind: "submit"; row: CapacityPlan }
  | { kind: "approve"; row: CapacityPlan }
  | { kind: "reject"; row: CapacityPlan }
  | null;

function YearPlans({ organizationId, schoolId, year, canManage, canApprove }: Props & { year: AcademicYear }) {
  const [history, setHistory] = useState(false);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const configId = year.academic_config_id;
  const detail = useResource<ConfigDetail | null>(
    async () => (configId ? getConfig(organizationId, schoolId, configId) : { ok: true as const, data: null as ConfigDetail | null }),
    `cap-config-${organizationId}-${schoolId}-${configId}`,
  );
  const plans = useResource(
    () => listCapacityPlans(organizationId, schoolId, { academicYearId: year.id, includeHistory: history }),
    `cap-plans-${organizationId}-${schoolId}-${year.id}-${history}-${version}`,
  );
  const campuses = useResource(() => listSchoolCampuses(organizationId, schoolId, 100, 0), `cap-campuses-${organizationId}-${schoolId}`);
  const campusName = new Map<number, string>(campuses.resource.state === "ready" ? campuses.resource.data.items.map((c) => [c.id, c.name]) : []);
  const config = detail.resource.state === "ready" ? detail.resource.data : null;
  const today = todayAtInstitution(new Date(), year.effective_timezone);

  function done(message: string) {
    setDialog(null);
    setNotice(message);
    setVersion((v) => v + 1);
  }
  const name = (p: CapacityPlan) => (p.scope_level === "SCHOOL" ? "Whole School" : config ? scopeName(config, p) : `${SCOPE[p.scope_level]} #${p.section_id ?? p.stream_id ?? p.class_id}`);

  if (!configId) return <Notice tone="warning">This academic year has no academic configuration, so capacity cannot be planned for it.</Notice>;

  return (
    <div className="space-y-4">
      {!canManage && <Notice>You can view capacity plans. Changing them needs the academic management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <Checkbox checked={history} onChange={(e) => setHistory(e.target.checked)}>Show earlier revisions and retired plans</Checkbox>
      <Section
        title="Capacity plans"
        description={`Planned and approved seats for ${year.name}.`}
        actions={canManage ? <Button variant="primary" onClick={() => setDialog({ kind: "create" })}>Add capacity plan</Button> : undefined}
      >
        <ResourceView resource={plans.resource} onRetry={plans.retry} label="Loading capacity plans">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No capacity plans">{history ? "None have been recorded for this year." : "No current plan is recorded for this year."}</EmptyState>
            ) : (
              <DataTable
                label="Capacity plans"
                rows={data.items}
                rowKey={(p) => p.id}
                columns={[
                  { header: "Applies to", cell: (p) => <span className="font-semibold text-heading">{name(p)}</span> },
                  { header: "Campus", cell: (p) => (p.campus_id ? (campusName.get(p.campus_id) ?? `Campus ${p.campus_id}`) : "Any Campus") },
                  { header: "Revision", cell: (p) => p.revision_number, nowrap: true },
                  { header: "Planned", cell: (p) => p.planned_capacity, nowrap: true },
                  { header: "Approved", cell: (p) => (p.approved_capacity === null ? "Not approved" : p.approved_capacity), nowrap: true },
                  { header: "Period", cell: (p) => `${formatDate(p.effective_from)} – ${p.effective_to ? formatDate(p.effective_to) : "year end"}`, nowrap: true },
                  {
                    header: "Status",
                    cell: (p) => {
                      const [tone, text] = STATE[p.status];
                      return <Badge tone={tone}>{text}</Badge>;
                    },
                  },
                  {
                    header: "Action",
                    cell: (p) => (
                      <div className="flex flex-wrap gap-2">
                        {canManage && p.status === "DRAFT" && (
                          <Button onClick={() => setDialog({ kind: "edit", row: p })} aria-label={`Edit capacity plan for ${name(p)}`}>Edit</Button>
                        )}
                        {canManage && p.status === "DRAFT" && (
                          <Button variant="primary" onClick={() => setDialog({ kind: "submit", row: p })} aria-label={`Submit capacity plan for ${name(p)} for approval`}>Submit for approval</Button>
                        )}
                        {p.status === "PENDING_APPROVAL" && p.approval_request_id !== null && (
                          <Link href={`/trusts/${organizationId}/approvals/${p.approval_request_id}`} className={linkClass} aria-label={`View the approval request for ${name(p)}`}>
                            Review request
                          </Link>
                        )}
                        {p.status === "PENDING_APPROVAL" && p.may_approve && (
                          <Button variant="primary" onClick={() => setDialog({ kind: "approve", row: p })} aria-label={p.approval_request_id === null ? `Approve capacity plan for ${name(p)}` : `Complete approval of capacity plan for ${name(p)}`}>
                            {p.approval_request_id === null ? "Approve" : "Complete approval"}
                          </Button>
                        )}
                        {p.status === "PENDING_APPROVAL" && p.may_reject && (
                          <Button onClick={() => setDialog({ kind: "reject", row: p })} aria-label={`Reject capacity plan for ${name(p)}`}>Reject</Button>
                        )}
                        {canManage && p.status === "APPROVED" && (!p.effective_to || p.effective_to >= today) && (
                          <Button onClick={() => setDialog({ kind: "revise", row: p })} aria-label={`Revise capacity plan for ${name(p)}`}>Revise</Button>
                        )}
                        {canManage && ["DRAFT", "REJECTED", "APPROVED"].includes(p.status) && (p.status !== "APPROVED" || canApprove) && (
                          <Button variant="danger" onClick={() => setDialog({ kind: "retire", row: p })} aria-label={`Retire capacity plan for ${name(p)}`}>Retire</Button>
                        )}
                        {p.status !== "DRAFT" && p.status !== "APPROVED" && p.status !== "PENDING_APPROVAL" && <span className="text-sm text-secondary">History</span>}
                      </div>
                    ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>
      <Resolution organizationId={organizationId} schoolId={schoolId} year={year} detail={config} campuses={campuses.resource.state === "ready" ? campuses.resource.data.items : []} today={today} refreshKey={version} />

      {dialog?.kind === "create" && (
        <CreateDialog organizationId={organizationId} schoolId={schoolId} year={year} detail={config} campuses={campuses.resource.state === "ready" ? campuses.resource.data.items.filter((c) => c.status === "ACTIVE") : []} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.kind === "edit" && <EditDialog organizationId={organizationId} schoolId={schoolId} year={year} row={dialog.row} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.kind === "revise" && <ReviseDialog organizationId={organizationId} schoolId={schoolId} row={dialog.row} today={today} onClose={() => setDialog(null)} onDone={done} />}
      {(dialog?.kind === "submit" || dialog?.kind === "approve" || dialog?.kind === "reject") && (
        <DecisionDialog organizationId={organizationId} schoolId={schoolId} kind={dialog.kind} row={dialog.row} onClose={() => setDialog(null)} onDone={done} onConflict={() => setVersion((v) => v + 1)} />
      )}
      {dialog?.kind === "retire" && (
        <ConfirmDialog
          title="Retire capacity plan"
          confirmLabel="Retire capacity plan"
          danger
          forbidden={FORBIDDEN}
          action={(): Promise<ApiResult<CapacityPlan>> => retireCapacityPlan(organizationId, schoolId, dialog.row.id, dialog.row.row_version, null)}
          onDone={() => done("Capacity plan retired. It stays visible as history.")}
          onClose={() => setDialog(null)}
          onConflict={() => setVersion((v) => v + 1)}
        >
          {dialog.row.status === "APPROVED"
            ? "Retiring an approved plan ends its authority from today. Days it already governed keep their capacity as history."
            : "Retiring takes this plan out of use without deleting it."}
        </ConfirmDialog>
      )}
    </div>
  );
}

const DECISION = {
  submit: { title: "Submit capacity plan for approval", button: "Submit for approval", note: "Reason", optional: true, done: "Capacity plan submitted for approval. It stays a pending request until it is decided." },
  approve: { title: "Approve capacity plan", button: "Approve capacity plan", note: null, optional: true, done: "Capacity plan approved. It now governs the capacity it states." },
  reject: { title: "Reject capacity plan", button: "Reject capacity plan", note: "Reason for rejecting", optional: true, done: "Capacity plan rejected. It is kept as history; the approved capacity is unchanged." },
} as const;

/** Submit, approve or reject one plan at the version the person saw: a stale version is refused by the server. */
function DecisionDialog({ organizationId, schoolId, kind, row, onClose, onDone, onConflict }: { organizationId: number; schoolId: number; kind: "submit" | "approve" | "reject"; row: CapacityPlan; onClose: () => void; onDone: (m: string) => void; onConflict: () => void }) {
  const copy = DECISION[kind];
  const [note, setNote] = useState("");
  const { pending, failure, run } = useAction();

  async function submit() {
    const text = note.trim() || null;
    const result = await run((): Promise<ApiResult<CapacityPlan>> =>
      kind === "submit"
        ? submitCapacityPlan(organizationId, schoolId, row.id, row.row_version, text)
        : kind === "approve"
          ? approveCapacityPlan(organizationId, schoolId, row.id, row.row_version)
          : rejectCapacityPlan(organizationId, schoolId, row.id, row.row_version, text),
    );
    if (result?.ok) onDone(copy.done);
    else if (result && !result.ok && (result.kind === "conflict" || result.kind === "forbidden")) onConflict();
  }

  return (
    <FormDialog title={copy.title} submitLabel={copy.button} pending={pending} danger={kind === "reject"} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        {kind === "submit" && "The plan stays pending until someone with the capacity approval permission decides it. An approved plan stays in force while a revision is pending."}
        {kind === "approve" && "This makes the plan the authoritative capacity."}
        {kind === "reject" && "Rejecting keeps the plan as history and leaves any approved capacity unchanged."}
      </p>
      {copy.note && (
        <FormField label={copy.note} optional>
          {(p) => <Textarea {...p} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}
        </FormField>
      )}
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

function unitsFor(detail: ConfigDetail | null, scope: CapacityScope): { id: number; label: string }[] {
  if (!detail) return [];
  if (scope === "CLASS") return detail.classes.filter((c) => c.status === "ACTIVE").map((c) => ({ id: c.id, label: c.name }));
  if (scope === "STREAM") return detail.streams.filter((c) => c.status === "ACTIVE").map((c) => ({ id: c.id, label: c.name }));
  if (scope === "SECTION") return detail.sections.filter((c) => c.status === "ACTIVE").map((c) => ({ id: c.id, label: scopeName(detail, { section_id: c.id }) }));
  return [];
}

function CreateDialog({
  organizationId,
  schoolId,
  year,
  detail,
  campuses,
  onClose,
  onDone,
}: {
  organizationId: number;
  schoolId: number;
  year: AcademicYear;
  detail: ConfigDetail | null;
  campuses: Campus[];
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [scope, setScope] = useState<CapacityScope>("SECTION");
  const [unit, setUnit] = useState("");
  const [campus, setCampus] = useState("");
  const [seats, setSeats] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [remarks, setRemarks] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const options = unitsFor(detail, scope);

  async function submit() {
    const p: Record<string, string> = {};
    if (scope !== "SCHOOL" && !unit) p.unit = "Choose what this plan applies to.";
    if (!/^\d+$/.test(seats.trim())) p.seats = "Enter the planned seats as a whole number, zero or more.";
    if (from && to && to < from) p.to = "The last day cannot be before the first day.";
    setErrors(p);
    if (Object.keys(p).length || !year.academic_config_id) return;
    const result = await run(() =>
      createCapacityPlan(organizationId, schoolId, {
        academic_year_id: year.id,
        config_id: year.academic_config_id as number,
        scope_level: scope,
        class_id: scope === "CLASS" ? Number(unit) : null,
        stream_id: scope === "STREAM" ? Number(unit) : null,
        section_id: scope === "SECTION" ? Number(unit) : null,
        campus_id: campus ? Number(campus) : null,
        planned_capacity: Number(seats),
        effective_from: from || null,
        effective_to: to || null,
        remarks: remarks.trim() || null,
      }),
    );
    if (result?.ok) onDone("Draft capacity plan recorded.");
  }

  return (
    <FormDialog title="Add capacity plan" submitLabel="Record draft" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The plan is recorded as a draft for {year.name}. Its dates must sit inside the year ({formatDate(year.starts_on)} to {formatDate(year.ends_on)}).
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Applies to">
          {(p) => (
            <Select {...p} value={scope} onChange={(e) => { setScope(e.target.value as CapacityScope); setUnit(""); }}>
              {CAPACITY_SCOPES.map((s) => (
                <option key={s} value={s}>{SCOPE[s]}</option>
              ))}
            </Select>
          )}
        </FormField>
        {scope !== "SCHOOL" && (
          <FormField label={SCOPE[scope].replace("A ", "").replace(/^./, (c) => c.toUpperCase())} error={errors.unit}>
            {(p) => (
              <Select {...p} value={unit} onChange={(e) => setUnit(e.target.value)}>
                <option value="">Choose…</option>
                {options.map((o) => (
                  <option key={o.id} value={o.id}>{o.label}</option>
                ))}
              </Select>
            )}
          </FormField>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Campus" optional hint="Leave blank when the plan is not tied to one Campus.">
          {(p) => (
            <Select {...p} value={campus} onChange={(e) => setCampus(e.target.value)}>
              <option value="">Any Campus</option>
              {campuses.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="Planned seats" error={errors.seats}>
          {(p) => <Input {...p} inputMode="numeric" value={seats} onChange={(e) => setSeats(e.target.value)} />}
        </FormField>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="First day" optional hint="Defaults to the first day of the year.">
          {(p) => <Input {...p} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Last day" optional error={errors.to} hint="Inclusive. Defaults to the last day of the year.">
          {(p) => <Input {...p} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Remarks" optional>
        {(p) => <Textarea {...p} rows={2} maxLength={500} value={remarks} onChange={(e) => setRemarks(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

function EditDialog({ organizationId, schoolId, year, row, onClose, onDone }: { organizationId: number; schoolId: number; year: AcademicYear; row: CapacityPlan; onClose: () => void; onDone: (m: string) => void }) {
  const [seats, setSeats] = useState(String(row.planned_capacity));
  const [from, setFrom] = useState(row.effective_from);
  const [to, setTo] = useState(row.effective_to ?? "");
  const [remarks, setRemarks] = useState(row.remarks ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!/^\d+$/.test(seats.trim())) p.seats = "Enter the planned seats as a whole number, zero or more.";
    if (!from) p.from = "Enter the first day.";
    if (to && from && to < from) p.to = "The last day cannot be before the first day.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const changes = {
      ...(Number(seats) !== row.planned_capacity ? { planned_capacity: Number(seats) } : {}),
      ...(from !== row.effective_from ? { effective_from: from } : {}),
      ...(to && to !== (row.effective_to ?? "") ? { effective_to: to } : {}),
      ...(remarks.trim() !== (row.remarks ?? "") ? { remarks: remarks.trim() } : {}),
    };
    if (Object.keys(changes).length === 0) return onClose();
    const result = await run(() => updateCapacityPlan(organizationId, schoolId, row.id, row.row_version, changes));
    if (result?.ok) onDone("Draft capacity plan updated.");
  }

  return (
    <FormDialog title="Edit draft capacity plan" submitLabel="Save changes" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">What the plan applies to is fixed. Only a draft can be edited; an approved plan is revised instead. The plan must sit inside {year.name}.</p>
      <FormField label="Planned seats" error={errors.seats}>
        {(p) => <Input {...p} inputMode="numeric" value={seats} onChange={(e) => setSeats(e.target.value)} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="First day" error={errors.from}>
          {(p) => <Input {...p} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Last day" optional error={errors.to} hint="Inclusive.">
          {(p) => <Input {...p} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Remarks" optional>
        {(p) => <Textarea {...p} rows={2} maxLength={500} value={remarks} onChange={(e) => setRemarks(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

function ReviseDialog({ organizationId, schoolId, row, today, onClose, onDone }: { organizationId: number; schoolId: number; row: CapacityPlan; today: string; onClose: () => void; onDone: (m: string) => void }) {
  const [seats, setSeats] = useState(String(row.planned_capacity));
  const [from, setFrom] = useState("");
  const [remarks, setRemarks] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!/^\d+$/.test(seats.trim())) return setError("Enter the planned seats as a whole number, zero or more.");
    setError(undefined);
    const result = await run(() => reviseCapacityPlan(organizationId, schoolId, row.id, row.row_version, { planned_capacity: Number(seats), remarks: remarks.trim() || null, effective_from: from || null }));
    if (result?.ok) onDone(`Draft revision ${result.data.revision_number} recorded. The current approved plan stays in force until a revision is approved.`);
  }

  return (
    <FormDialog title="Revise approved capacity plan" submitLabel="Record draft revision" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        This records a new draft revision. The approved plan stays authoritative until the revision is approved, and days it already governed are never
        rewritten. A revision can take effect from today ({formatDate(today)}) or later.
      </p>
      <FormField label="Planned seats" error={error}>
        {(p) => <Input {...p} inputMode="numeric" value={seats} onChange={(e) => setSeats(e.target.value)} />}
      </FormField>
      <FormField label="Takes effect from" optional hint="Defaults to today or the plan’s own first day, whichever is later.">
        {(p) => <Input {...p} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
      </FormField>
      <FormField label="Remarks" optional>
        {(p) => <Textarea {...p} rows={2} maxLength={500} value={remarks} onChange={(e) => setRemarks(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

/** The effective capacity exactly as the server resolves it for a part of the structure on a date. */
function Resolution({ organizationId, schoolId, year, detail, campuses, today, refreshKey }: { organizationId: number; schoolId: number; year: AcademicYear; detail: ConfigDetail | null; campuses: Campus[]; today: string; refreshKey: number }) {
  const [scope, setScope] = useState<CapacityScope>("SCHOOL");
  const [unit, setUnit] = useState("");
  const [campus, setCampus] = useState("");
  const [asOf, setAsOf] = useState(today);
  const [asked, setAsked] = useState<{ q: Parameters<typeof resolveCapacity>[2]; n: number } | null>(null);
  const options = unitsFor(detail, scope);
  const result = useResource<CapacityResolution | null>(
    async () => (asked ? resolveCapacity(organizationId, schoolId, asked.q) : { ok: true as const, data: null }),
    `cap-resolve-${organizationId}-${schoolId}-${year.id}-${asked ? JSON.stringify(asked.q) : "none"}-${asked?.n ?? 0}-${refreshKey}`,
  );

  function ask() {
    setAsked({
      n: (asked?.n ?? 0) + 1,
      q: {
        academicYearId: year.id,
        ...(scope === "CLASS" && unit ? { classId: Number(unit) } : {}),
        ...(scope === "STREAM" && unit ? { streamId: Number(unit) } : {}),
        ...(scope === "SECTION" && unit ? { sectionId: Number(unit) } : {}),
        ...(campus ? { campusId: Number(campus) } : {}),
        asOf,
      },
    });
  }

  return (
    <Section title="Effective capacity" description="What the server resolves for a part of the structure on a date. Nothing here is calculated in the browser.">
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-4">
          <FormField label="Resolve for">
            {(p) => (
              <Select {...p} value={scope} onChange={(e) => { setScope(e.target.value as CapacityScope); setUnit(""); }}>
                {CAPACITY_SCOPES.map((s) => (
                  <option key={s} value={s}>{SCOPE[s]}</option>
                ))}
              </Select>
            )}
          </FormField>
          {scope !== "SCHOOL" && (
            <FormField label="Part of the structure">
              {(p) => (
                <Select {...p} value={unit} onChange={(e) => setUnit(e.target.value)}>
                  <option value="">Choose…</option>
                  {options.map((o) => (
                    <option key={o.id} value={o.id}>{o.label}</option>
                  ))}
                </Select>
              )}
            </FormField>
          )}
          <FormField label="Campus" optional>
            {(p) => (
              <Select {...p} value={campus} onChange={(e) => setCampus(e.target.value)}>
                <option value="">Any Campus</option>
                {campuses.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="As of">
            {(p) => <Input {...p} type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />}
          </FormField>
        </div>
        <div><Button onClick={ask} disabled={scope !== "SCHOOL" && !unit}>Show effective capacity</Button></div>
        {asked && (
          <ResourceView resource={result.resource} onRetry={result.retry} label="Resolving capacity">
            {(r) =>
              r && (
                <DetailList
                  items={[
                    ["Effective capacity", r.resolved_capacity === null ? "None resolved" : `${r.resolved_capacity} seats`],
                    ["Source", r.source_kind.replace(/_/g, " ").toLowerCase()],
                    ["Resolved at", r.resolved_scope ? r.resolved_scope.toLowerCase() : "—"],
                    ["Approval", r.approval_status ? r.approval_status.replace(/_/g, " ").toLowerCase() : "—"],
                    ["Authoritative", r.is_authoritative ? "Yes: an approved plan" : "No: advisory only"],
                    ["Inherited", r.is_inherited ? "Yes, from a broader plan" : "No"],
                    ["As of", formatDate(r.as_of_date)],
                    ...(r.inherited_aggregate_capacity !== null ? ([["Inherited aggregate", `${r.inherited_aggregate_capacity} seats`]] as [string, string][]) : []),
                    ...(r.physical_advisory ? ([["Physical advisory", advisoryText(r.physical_advisory)]] as [string, string][]) : []),
                    ...(r.aggregate_advisory ? ([["Aggregate advisory", advisoryText(r.aggregate_advisory)]] as [string, string][]) : []),
                  ]}
                />
              )
            }
          </ResourceView>
        )}
      </div>
    </Section>
  );
}
