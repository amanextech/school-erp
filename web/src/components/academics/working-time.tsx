"use client";

/**
 * SCH-027: working patterns, School shifts and the server's working-day answer. Both registers follow one
 * lifecycle: a draft is amended and then activated; an operating record is retired, never rewritten; recorded
 * history is voided with a reason. Which record governs a date is decided by the server, not here.
 */

import { useState, type ReactNode } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, EmptyState, FieldGroup, FormDialog, FormField, Input, Notice, Section, Select, type BadgeTone } from "@/design-system";
import { listYears, type AcademicYear } from "@/lib/api/academics";
import type { ApiResult } from "@/lib/api/client";
import { getWorkingDay, listSchoolCampuses, type Campus, type WorkingDay } from "@/lib/api/organizations";
import {
  WEEKDAYS,
  activateShift,
  activateWorkingPattern,
  createShift,
  createWorkingPattern,
  listShifts,
  listWorkingPatterns,
  retireShift,
  retireWorkingPattern,
  updateShift,
  updateWorkingPattern,
  voidShift,
  voidWorkingPattern,
  type EffectiveRecord,
  type PatternChanges,
  type PatternRules,
  type PatternType,
  type SchoolShift,
  type ShiftChanges,
  type Weekday,
  type WorkingPattern,
} from "@/lib/api/working-patterns";
import { INSTITUTION_TIME_ZONE_LABEL, formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

const DAY: Record<Weekday, string> = { MON: "Monday", TUE: "Tuesday", WED: "Wednesday", THU: "Thursday", FRI: "Friday", SAT: "Saturday", SUN: "Sunday" };
const short = (days: Weekday[]) => days.map((d) => DAY[d].slice(0, 3)).join(", ");
const ORDINAL = ["1st", "2nd", "3rd", "4th", "5th"];
const WORKWEEK: Weekday[] = ["MON", "TUE", "WED", "THU", "FRI"];
const PATTERN_TYPES: Record<PatternType, string> = {
  WEEKLY: "Same days every week",
  ALTERNATING_WEEKS: "Two weeks that alternate",
  WEEK_OF_MONTH: "Some days in certain weeks of the month",
};

interface Dated {
  effective_from: string;
  effective_to: string | null;
  assignment_state?: string | null;
  assignment_ends_on?: string | null;
}

/** The first day a record no longer applies: its own end or its Campus assignment's, whichever is sooner. */
const endOf = (r: Dated) => [r.effective_to, r.assignment_ends_on].filter((d): d is string => !!d).sort()[0] ?? null;
const PAST = ["Ended", "Assignment ended", "Withdrawn"];

/** What a record means on a date: the server stores a lifecycle state and dates, and both matter. */
export function standing(r: Dated & { status: string }, today: string): [BadgeTone, string] {
  if (r.status === "CANCELLED") return ["grey", "Withdrawn"];
  // A Campus pattern or shift stops with the assignment it was set up under; the server says where that stands.
  if (r.assignment_state === "NONE") return ["grey", "Not in effect"];
  if (r.assignment_state === "ENDED") return ["grey", "Assignment ended"];
  if (r.status === "DRAFT") return ["amber", "Draft"];
  if (r.effective_to !== null && r.effective_to <= today) return ["grey", "Ended"];
  if (r.effective_from > today) return ["blue", "Scheduled"];
  // Retired, or its assignment ending, with the date still ahead: it governs until then.
  if (r.status === "RETIRED" || r.assignment_ends_on) return ["green", "Current, ending"];
  return ["green", "Current"];
}

function describePattern(p: WorkingPattern): string {
  if (p.pattern_type === "ALTERNATING_WEEKS")
    return `First week: ${short(p.weekdays_json)}; other week: ${short(p.alternate_weekdays_json ?? [])} (cycle from ${formatDate(p.anchor_date)})`;
  if (p.pattern_type === "WEEK_OF_MONTH") {
    const rules = Object.entries(p.week_of_month_rules_json ?? {}) as [Weekday, number[]][];
    const every = p.weekdays_json.filter((d) => !rules.some(([day]) => day === d));
    return [short(every), ...rules.map(([day, weeks]) => `${DAY[day]}: ${weeks.map((w) => ORDINAL[w - 1]).join(", ")} of the month`)].filter(Boolean).join("; ");
  }
  return short(p.weekdays_json);
}

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
  /** Recording or voiding past configuration is a School administrator's act, on top of managing. */
  canRecordHistory: boolean;
}

interface Kind<T extends EffectiveRecord> {
  noun: string;
  Noun: string;
  forbidden: string;
  activate: (row: T) => Promise<ApiResult<T>>;
  retire: (row: T, effectiveTo: string | null) => Promise<ApiResult<T>>;
  voidRecord: (row: T, reason: string) => Promise<ApiResult<T>>;
}

type Dialog<T> = { kind: "create" } | { kind: "edit" | "activate" | "retire" | "withdraw" | "void"; row: T } | null;

function useCampuses(organizationId: number, schoolId: number) {
  const campuses = useResource(() => listSchoolCampuses(organizationId, schoolId, 100, 0), `wt-campuses-${organizationId}-${schoolId}`);
  const all: Campus[] = campuses.resource.state === "ready" ? campuses.resource.data.items : [];
  return {
    eligible: all.filter((c) => c.status === "ACTIVE"),
    name: (id: number | null) => (id === null ? "Whole School" : (all.find((c) => c.id === id)?.name ?? `Campus ${id}`)),
  };
}

function Register<T extends EffectiveRecord>({
  kind,
  title,
  description,
  load,
  loadKey,
  columns,
  form,
  canManage,
  canRecordHistory,
  onChanged,
  advice,
}: {
  kind: Kind<T>;
  title: string;
  description: string;
  load: () => Promise<ApiResult<{ items: T[] }>>;
  loadKey: string;
  columns: { header: string; cell: (row: T) => ReactNode; nowrap?: boolean }[];
  form: (row: T | null, close: () => void, done: (message: string) => void) => ReactNode;
  canManage: boolean;
  canRecordHistory: boolean;
  onChanged?: () => void;
  advice?: (rows: T[]) => ReactNode;
}) {
  const [all, setAll] = useState(false);
  const [dialog, setDialog] = useState<Dialog<T>>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const records = useResource(load, `${loadKey}-${version}`);
  const today = todayAtInstitution();
  const reload = () => {
    setVersion((v) => v + 1);
    onChanged?.();
  };
  function done(message: string) {
    setDialog(null);
    setNotice(message);
    reload();
  }
  const close = () => setDialog(null);

  function actions(r: T) {
    if (r.status === "CANCELLED") return <span className="text-sm text-secondary">History</span>;
    const mayChange = canManage && (!r.is_historical || canRecordHistory);
    const endingLater = r.status === "RETIRED" && !r.is_historical && r.effective_to !== null && r.effective_to > today;
    const offered: ReactNode[] = [];
    const add = (action: "edit" | "activate" | "retire" | "withdraw" | "void", label: string, variant?: "primary" | "danger", text = label) =>
      offered.push(
        <Button key={action} variant={variant} onClick={() => setDialog({ kind: action, row: r })} aria-label={`${label} ${r.name}`}>
          {text}
        </Button>,
      );
    const [, state] = standing(r, today);
    if (mayChange && r.status === "DRAFT" && !["Not in effect", "Assignment ended"].includes(state)) {
      add("edit", "Edit");
      add("activate", "Activate", "primary");
    }
    if (mayChange && !r.is_historical) {
      if (r.status === "DRAFT") add("withdraw", "Withdraw", "danger");
      if (r.status === "ACTIVE") add("retire", "Retire", "danger");
      if (endingLater) add("retire", "Retire", "danger", "End sooner");
    }
    if (canManage && canRecordHistory && r.is_historical) add("void", "Void", "danger");
    return offered.length ? <div className="flex flex-wrap gap-2">{offered}</div> : <span className="text-sm text-secondary">—</span>;
  }

  return (
    <div className="space-y-4">
      {notice && <Notice tone="success">{notice}</Notice>}
      <Checkbox checked={all} onChange={(e) => setAll(e.target.checked)}>Show ended and withdrawn records</Checkbox>
      <Section
        title={title}
        description={description}
        actions={canManage ? <Button variant="primary" onClick={() => setDialog({ kind: "create" })}>{`Add ${kind.noun}`}</Button> : undefined}
      >
        <ResourceView resource={records.resource} onRetry={records.retry} label={`Loading ${kind.noun}s`}>
          {(data) => {
            const rows = data.items.filter((r) => all || !PAST.includes(standing(r, today)[1]));
            const table = rows.length === 0 ? (
              <EmptyState title={`No ${kind.noun}s`}>{all ? "None have been recorded." : "None is current, scheduled or in draft."}</EmptyState>
            ) : (
              <DataTable
                label={title}
                rows={rows}
                rowKey={(r) => r.id}
                columns={[
                  ...columns,
                  {
                    header: "Period",
                    cell: (r) => {
                      const end = endOf(r);
                      return end ? `${formatDate(r.effective_from)} to before ${formatDate(end)}` : `From ${formatDate(r.effective_from)}`;
                    },
                  },
                  {
                    header: "Status",
                    cell: (r) => {
                      const [tone, text] = standing(r, today);
                      return (
                        <span className="flex flex-wrap items-center gap-1">
                          <Badge tone={tone}>{text}</Badge>
                          {r.is_historical && <Badge tone="blue">Recorded history</Badge>}
                          {r.historical_reason && <span className="block text-xs text-secondary">{r.historical_reason}</span>}
                        </span>
                      );
                    },
                  },
                  { header: "Action", cell: actions },
                ]}
              />
            );
            return (
              <div className="space-y-3">
                {advice?.(data.items)}
                {table}
              </div>
            );
          }}
        </ResourceView>
      </Section>

      {dialog?.kind === "create" && form(null, close, done)}
      {dialog?.kind === "edit" && form(dialog.row, close, done)}
      {(dialog?.kind === "activate" || dialog?.kind === "withdraw") && (
        <ConfirmDialog
          title={dialog.kind === "activate" ? `Activate ${kind.noun}` : `Withdraw draft ${kind.noun}`}
          confirmLabel={dialog.kind === "activate" ? "Activate" : "Withdraw"}
          danger={dialog.kind === "withdraw"}
          forbidden={kind.forbidden}
          action={() => (dialog.kind === "activate" ? kind.activate(dialog.row) : kind.retire(dialog.row, null))}
          onDone={() => done(dialog.kind === "activate" ? `${kind.Noun} activated.` : "Draft withdrawn. It stays visible as history.")}
          onClose={close}
          onConflict={reload}
        >
          {dialog.kind === "withdraw"
            ? `${dialog.row.name} never took effect. Withdrawing keeps it as history.`
            : dialog.row.is_historical
              ? `${dialog.row.name} is recorded as past history and cannot be amended afterwards.`
              : `${dialog.row.name} takes effect from ${formatDate(dialog.row.effective_from)} and can no longer be amended.`}
        </ConfirmDialog>
      )}
      {dialog?.kind === "retire" && <RetireDialog kind={kind} row={dialog.row} onClose={close} onDone={done} onConflict={reload} />}
      {dialog?.kind === "void" && <VoidDialog kind={kind} row={dialog.row} onClose={close} onDone={done} onConflict={reload} />}
    </div>
  );
}

interface LifecycleProps<T extends EffectiveRecord> {
  kind: Kind<T>;
  row: T;
  onClose: () => void;
  onDone: (message: string) => void;
  onConflict: () => void;
}

function RetireDialog<T extends EffectiveRecord>({ kind, row, onClose, onDone, onConflict }: LifecycleProps<T>) {
  const [to, setTo] = useState("");
  const { pending, failure, run } = useAction();
  async function submit() {
    const result = await run(() => kind.retire(row, to || null));
    if (result?.ok) onDone(`${kind.Noun} retired. The days it has governed are unchanged.`);
    else if (result && !result.ok && result.kind === "conflict") onConflict();
  }
  return (
    <FormDialog title={`Retire ${kind.noun}`} submitLabel="Retire" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        {row.name}: past days keep what governed them. A record that has not started yet, or starts today with no later end date, is withdrawn.
      </p>
      <FormField label="No longer applies from" optional hint="Leave blank to end it today. It cannot be a past date.">
        {(p) => <Input {...p} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden={kind.forbidden} />
    </FormDialog>
  );
}

function VoidDialog<T extends EffectiveRecord>({ kind, row, onClose, onDone, onConflict }: LifecycleProps<T>) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();
  async function submit() {
    if (!reason.trim()) return setError("Enter why this record is wrong.");
    setError(undefined);
    const result = await run(() => kind.voidRecord(row, reason.trim()));
    if (result?.ok) onDone("Historical record voided. It stays visible as withdrawn.");
    else if (result && !result.ok && result.kind === "conflict") onConflict();
  }
  return (
    <FormDialog title={`Void historical ${kind.noun}`} submitLabel="Void record" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">{row.name} stops applying to its past dates and is kept as a withdrawn record. A corrected one can then be recorded.</p>
      <FormField label="Reason for the correction" error={error}>
        {(p) => <Input {...p} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden={kind.forbidden} />
    </FormDialog>
  );
}

/** Campus, period and past-history fields shared by both record forms. */
function useApplies(row: EffectiveRecord | null) {
  const [campus, setCampus] = useState(row?.campus_id ? String(row.campus_id) : "");
  const [from, setFrom] = useState(row?.effective_from ?? "");
  const [to, setTo] = useState(row?.effective_to ?? "");
  const [historical, setHistorical] = useState(row?.is_historical ?? false);
  const [reason, setReason] = useState("");
  function check(errors: Record<string, string>) {
    if (!from) errors.from = "Enter the first day.";
    if (to && from && to <= from) errors.to = "This must be after the first day.";
    if (!row && historical && !to) errors.to = "A past record needs the day it stopped applying.";
    if (!row && historical && !reason.trim()) errors.reason = "Enter why this past record is being added.";
  }
  const created = () => ({
    campus_id: campus ? Number(campus) : null,
    effective_from: from,
    effective_to: to || null,
    historical,
    ...(historical ? { historical_reason: reason.trim() } : {}),
  });
  const changed = (r: EffectiveRecord) => ({
    ...(campus && Number(campus) !== r.campus_id ? { campus_id: Number(campus) } : {}),
    ...(!campus && r.campus_id !== null ? { clear_campus: true } : {}),
    ...(from !== r.effective_from ? { effective_from: from } : {}),
    ...(to && to !== r.effective_to ? { effective_to: to } : {}),
    ...(!to && r.effective_to !== null ? { clear_effective_to: true } : {}),
  });
  return { campus, setCampus, from, setFrom, to, setTo, historical, setHistorical, reason, setReason, check, created, changed };
}

function AppliesFields({
  state,
  row,
  campuses,
  campusName,
  canRecordHistory,
  errors,
}: {
  state: ReturnType<typeof useApplies>;
  row: EffectiveRecord | null;
  campuses: Campus[];
  campusName: (id: number | null) => string;
  canRecordHistory: boolean;
  errors: Record<string, string>;
}) {
  const kept = row?.campus_id && !campuses.some((c) => c.id === row.campus_id) ? row.campus_id : null;
  return (
    <>
      <FormField label="Campus" optional hint="Leave as Whole School unless one Campus works differently.">
        {(p) => (
          <Select {...p} value={state.campus} onChange={(e) => state.setCampus(e.target.value)}>
            <option value="">Whole School</option>
            {kept && <option value={kept}>{`${campusName(kept)} (no longer eligible)`}</option>}
            {campuses.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </Select>
        )}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="From" error={errors.from}>
          {(p) => <Input {...p} type="date" value={state.from} onChange={(e) => state.setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Until" optional={!state.historical} error={errors.to} hint="The first day it no longer applies.">
          {(p) => <Input {...p} type="date" value={state.to} onChange={(e) => state.setTo(e.target.value)} />}
        </FormField>
      </div>
      {!row && canRecordHistory && (
        <Checkbox checked={state.historical} onChange={(e) => state.setHistorical(e.target.checked)} hint="For configuration that ended before this system was in use. It cannot change dates already governed.">
          This is a past record
        </Checkbox>
      )}
      {!row && state.historical && (
        <FormField label="Why it is being recorded" error={errors.reason}>
          {(p) => <Input {...p} maxLength={500} value={state.reason} onChange={(e) => state.setReason(e.target.value)} />}
        </FormField>
      )}
    </>
  );
}

function CodeAndName({ row, code, setCode, name, setName, errors }: { row: EffectiveRecord | null; code: string; setCode: (v: string) => void; name: string; setName: (v: string) => void; errors: Record<string, string> }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <FormField label="Code" error={errors.code} hint={row ? "A code cannot be changed." : "Reusing an ended record's code makes its next revision."}>
        {(p) => <Input {...p} maxLength={40} disabled={!!row} value={code} onChange={(e) => setCode(e.target.value)} />}
      </FormField>
      <FormField label="Name" error={errors.name}>
        {(p) => <Input {...p} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
    </div>
  );
}

function Weekdays({ legend, value, onChange, error }: { legend: string; value: Weekday[]; onChange: (days: Weekday[]) => void; error?: string }) {
  return (
    <FieldGroup legend={legend}>
      <div className="flex flex-wrap gap-x-4">
        {WEEKDAYS.map((d) => (
          <Checkbox key={d} checked={value.includes(d)} onChange={(e) => onChange(WEEKDAYS.filter((x) => (x === d ? e.target.checked : value.includes(x))))}>
            {DAY[d]}
          </Checkbox>
        ))}
      </div>
      {error && <p className="text-xs font-medium text-danger-text">{error}</p>}
    </FieldGroup>
  );
}

interface FormProps<T> {
  organizationId: number;
  schoolId: number;
  row: T | null;
  campuses: Campus[];
  campusName: (id: number | null) => string;
  canRecordHistory: boolean;
  onClose: () => void;
  onDone: (message: string) => void;
}

function PatternForm({ organizationId, schoolId, row, campuses, campusName, canRecordHistory, onClose, onDone, years }: FormProps<WorkingPattern> & { years: AcademicYear[] }) {
  const applies = useApplies(row);
  const [code, setCode] = useState(row?.pattern_code ?? "");
  const [name, setName] = useState(row?.name ?? "");
  const [type, setType] = useState<PatternType>(row?.pattern_type ?? "WEEKLY");
  const [days, setDays] = useState<Weekday[]>(row?.weekdays_json ?? WORKWEEK);
  const [other, setOther] = useState<Weekday[]>(row?.alternate_weekdays_json ?? WORKWEEK);
  const [anchor, setAnchor] = useState(row?.anchor_date ?? "");
  const [weeks, setWeeks] = useState<Partial<Record<Weekday, number[]>>>(row?.week_of_month_rules_json ?? {});
  const [year, setYear] = useState(row?.academic_year_id ? String(row.academic_year_id) : "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  // The server refuses a closed year, and for past history a year that never took effect.
  const offered = years.filter((y) => (applies.historical ? !!y.activated_at : !["CLOSED", "ARCHIVED"].includes(y.status)) || y.id === row?.academic_year_id);

  function rules(): PatternRules {
    const chosen = Object.fromEntries(days.filter((d) => weeks[d]?.length).map((d) => [d, weeks[d]]));
    return {
      pattern_type: type,
      weekdays: days,
      ...(type === "ALTERNATING_WEEKS" ? { anchor_date: anchor, alternate_weekdays: other } : {}),
      ...(type === "WEEK_OF_MONTH" ? { week_of_month_rules: chosen } : {}),
    };
  }

  async function submit() {
    const problems: Record<string, string> = {};
    if (!code.trim()) problems.code = "Enter a code.";
    if (!name.trim()) problems.name = "Enter a name.";
    if (!days.length) problems.days = "Choose at least one weekday.";
    if (type === "ALTERNATING_WEEKS" && !anchor) problems.anchor = "Enter a date in the first week of the cycle.";
    if (type === "WEEK_OF_MONTH" && !days.some((d) => weeks[d]?.length)) problems.weeks = "Choose the weeks for at least one weekday, or use the same days every week.";
    applies.check(problems);
    setErrors(problems);
    if (Object.keys(problems).length) return;

    let result;
    if (!row) {
      result = await run(() =>
        createWorkingPattern(organizationId, schoolId, {
          pattern_code: code.trim(),
          name: name.trim(),
          ...rules(),
          academic_year_id: year ? Number(year) : null,
          ...applies.created(),
        }),
      );
    } else {
      const before: PatternRules = {
        pattern_type: row.pattern_type,
        weekdays: row.weekdays_json,
        ...(row.pattern_type === "ALTERNATING_WEEKS" ? { anchor_date: row.anchor_date ?? "", alternate_weekdays: row.alternate_weekdays_json ?? [] } : {}),
        ...(row.pattern_type === "WEEK_OF_MONTH" ? { week_of_month_rules: row.week_of_month_rules_json ?? {} } : {}),
      };
      const changes: PatternChanges = {
        ...applies.changed(row),
        ...(name.trim() !== row.name ? { name: name.trim() } : {}),
        ...(JSON.stringify(rules()) !== JSON.stringify(before) ? rules() : {}),
        ...(year && Number(year) !== row.academic_year_id ? { academic_year_id: Number(year) } : {}),
        ...(!year && row.academic_year_id !== null ? { clear_academic_year: true } : {}),
      };
      if (!Object.keys(changes).length) return onClose();
      result = await run(() => updateWorkingPattern(organizationId, schoolId, row.id, row.row_version, changes));
    }
    if (result?.ok) onDone(row ? "Draft updated." : "Draft working pattern recorded. It applies once activated.");
  }

  return (
    <FormDialog title={row ? "Edit draft working pattern" : "Add working pattern"} submitLabel={row ? "Save draft" : "Record draft"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <CodeAndName row={row} code={code} setCode={setCode} name={name} setName={setName} errors={errors} />
      <FormField label="Pattern">
        {(p) => (
          <Select {...p} value={type} onChange={(e) => setType(e.target.value as PatternType)}>
            {Object.entries(PATTERN_TYPES).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </Select>
        )}
      </FormField>
      <Weekdays legend="Working weekdays" value={days} onChange={setDays} error={errors.days} />
      {type === "ALTERNATING_WEEKS" && (
        <>
          <FormField label="First week starts" error={errors.anchor} hint="Weeks of seven days are counted from this date: working weekdays first, then the other week.">
            {(p) => <Input {...p} type="date" value={anchor} onChange={(e) => setAnchor(e.target.value)} />}
          </FormField>
          <Weekdays legend="Weekdays in the other week" value={other} onChange={setOther} />
        </>
      )}
      {type === "WEEK_OF_MONTH" && (
        <>
          <p className="text-sm text-secondary">Tick the weeks for a day that works only in some weeks. A day with none ticked works every week.</p>
          {days.map((d) => (
            <FieldGroup key={d} legend={`${DAY[d]} of the month`}>
              <div className="flex flex-wrap gap-x-4">
                {ORDINAL.map((label, i) => (
                  <Checkbox
                    key={label}
                    checked={!!weeks[d]?.includes(i + 1)}
                    onChange={(e) =>
                      setWeeks({ ...weeks, [d]: [1, 2, 3, 4, 5].filter((n) => (n === i + 1 ? e.target.checked : !!weeks[d]?.includes(n))) })
                    }
                  >
                    {label}
                  </Checkbox>
                ))}
              </div>
            </FieldGroup>
          ))}
          {errors.weeks && <p className="text-xs font-medium text-danger-text">{errors.weeks}</p>}
        </>
      )}
      <FormField label="Academic year" optional hint="A pattern for one year takes precedence over one for any year.">
        {(p) => (
          <Select {...p} value={year} onChange={(e) => setYear(e.target.value)}>
            <option value="">Any year</option>
            {offered.map((y) => (
              <option key={y.id} value={y.id}>{`${y.name} (${formatDate(y.starts_on)} to ${formatDate(y.ends_on)})`}</option>
            ))}
          </Select>
        )}
      </FormField>
      <AppliesFields state={applies} row={row} campuses={campuses} campusName={campusName} canRecordHistory={canRecordHistory} errors={errors} />
      <ActionError failure={failure} forbidden="You do not have permission to manage working patterns for this School." />
    </FormDialog>
  );
}

function ShiftForm({ organizationId, schoolId, row, campuses, campusName, canRecordHistory, onClose, onDone }: FormProps<SchoolShift>) {
  const applies = useApplies(row);
  const [code, setCode] = useState(row?.shift_code ?? "");
  const [name, setName] = useState(row?.name ?? "");
  const [start, setStart] = useState(row?.start_time_local ?? "");
  const [end, setEnd] = useState(row?.end_time_local ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const problems: Record<string, string> = {};
    if (!code.trim()) problems.code = "Enter a code.";
    if (!name.trim()) problems.name = "Enter a name.";
    if (!start) problems.start = "Enter the start time.";
    if (!end) problems.end = "Enter the end time.";
    else if (start && end <= start) problems.end = "The end time must be later than the start time.";
    applies.check(problems);
    setErrors(problems);
    if (Object.keys(problems).length) return;

    let result;
    if (!row) {
      result = await run(() =>
        createShift(organizationId, schoolId, { shift_code: code.trim(), name: name.trim(), start_time_local: start, end_time_local: end, ...applies.created() }),
      );
    } else {
      const changes: ShiftChanges = {
        ...applies.changed(row),
        ...(name.trim() !== row.name ? { name: name.trim() } : {}),
        ...(start !== row.start_time_local ? { start_time_local: start } : {}),
        ...(end !== row.end_time_local ? { end_time_local: end } : {}),
      };
      if (!Object.keys(changes).length) return onClose();
      result = await run(() => updateShift(organizationId, schoolId, row.id, row.row_version, changes));
    }
    if (result?.ok) onDone(row ? "Draft updated." : "Draft shift recorded. It applies once activated.");
  }

  return (
    <FormDialog title={row ? "Edit draft shift" : "Add shift"} submitLabel={row ? "Save draft" : "Record draft"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <CodeAndName row={row} code={code} setCode={setCode} name={name} setName={setName} errors={errors} />
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Starts at" error={errors.start}>
          {(p) => <Input {...p} type="time" value={start} onChange={(e) => setStart(e.target.value)} />}
        </FormField>
        <FormField label="Ends at" error={errors.end} hint="The same day; overnight shifts are not supported.">
          {(p) => <Input {...p} type="time" value={end} onChange={(e) => setEnd(e.target.value)} />}
        </FormField>
      </div>
      <AppliesFields state={applies} row={row} campuses={campuses} campusName={campusName} canRecordHistory={canRecordHistory} errors={errors} />
      <ActionError failure={failure} forbidden="You do not have permission to manage shifts for this School." />
    </FormDialog>
  );
}

const SOURCE: Record<string, string> = {
  CALENDAR_EXCEPTION: "a working-day exception in the academic calendar",
  CALENDAR_HOLIDAY: "a holiday or vacation in the academic calendar",
  WORKING_PATTERN: "a working pattern",
  SCHOOL_SETTING_DEFAULT: "the School's default working days, as no working pattern applies",
};

/** The server's answer for one date, optionally for one Campus. */
function Resolution({ organizationId, schoolId, campuses }: { organizationId: number; schoolId: number; campuses: Campus[] }) {
  const [date, setDate] = useState(() => todayAtInstitution());
  const [campus, setCampus] = useState("");
  const [answer, setAnswer] = useState<WorkingDay | null>(null);
  const { pending, failure, run } = useAction();
  async function check() {
    if (!date) return;
    setAnswer(null);
    const result = await run(() => getWorkingDay(organizationId, schoolId, date, campus ? Number(campus) : null));
    if (result?.ok) setAnswer(result.data);
  }
  return (
    <Section title="Working day on a date" description="What the calendar and the working patterns say together.">
      <div className="space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <FormField label="Date">
            {(p) => <Input {...p} type="date" value={date} onChange={(e) => { setDate(e.target.value); setAnswer(null); }} />}
          </FormField>
          <FormField label="Resolve for Campus">
            {(p) => (
              <Select {...p} value={campus} onChange={(e) => { setCampus(e.target.value); setAnswer(null); }}>
                <option value="">Whole School</option>
                {campuses.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </Select>
            )}
          </FormField>
          <Button disabled={pending || !date} onClick={() => void check()}>Check working day</Button>
        </div>
        <ActionError failure={failure} forbidden="You do not have permission to view the school calendar." />
        {answer && (
          <Notice tone={answer.is_working_day ? "success" : "info"}>
            <p>
              {formatDate(answer.target_date)} is {answer.is_working_day ? "a working day" : "not a working day"}, decided by {SOURCE[answer.resolution_source] ?? answer.resolution_source}
              {answer.from_historical_record ? " (recorded history)" : ""}.
            </p>
            {answer.operating_windows.length > 0 && (
              <p>Hours (IST): {answer.operating_windows.map((w) => `${w.name} ${w.start_time_local}–${w.end_time_local}`).join("; ")}.</p>
            )}
          </Notice>
        )}
      </div>
    </Section>
  );
}

/** Campuses with a newer assignment to the School that has no activated record of its own yet. */
function reassigned(campuses: Campus[], rows: EffectiveRecord[]) {
  return campuses.filter(
    (c) =>
      rows.some((r) => r.campus_id === c.id && r.superseded_by_reassignment) &&
      !rows.some((r) => r.campus_id === c.id && !r.superseded_by_reassignment && !["DRAFT", "CANCELLED"].includes(r.status) && ["CURRENT", "UPCOMING"].includes(r.assignment_state ?? "")),
  );
}

export function WorkingPatterns({ organizationId, schoolId, canManage, canRecordHistory }: Props) {
  const campuses = useCampuses(organizationId, schoolId);
  const years = useResource(() => listYears(organizationId, schoolId, 100, 0), `wt-years-${organizationId}-${schoolId}`);
  const yearRows = years.resource.state === "ready" ? years.resource.data.items : [];
  const [changes, setChanges] = useState(0);
  const forbidden = "You do not have permission to manage working patterns for this School.";
  return (
    <div className="space-y-4">
      <Notice>
        A working pattern sets which weekdays work. A Campus pattern takes precedence over a School-wide one. Holidays and working-day exceptions are set in
        Academic calendars and override the pattern.
      </Notice>
      {!canManage && <Notice>You can view working patterns. Changing them needs the academic calendar management permission.</Notice>}
      <Register<WorkingPattern>
        kind={{
          noun: "working pattern",
          Noun: "Working pattern",
          forbidden,
          activate: (r) => activateWorkingPattern(organizationId, schoolId, r.id, r.row_version),
          retire: (r, to) => retireWorkingPattern(organizationId, schoolId, r.id, r.row_version, to),
          voidRecord: (r, reason) => voidWorkingPattern(organizationId, schoolId, r.id, r.row_version, reason),
        }}
        title="Working patterns"
        description="Which weekdays work, for the School or one Campus."
        load={() => listWorkingPatterns(organizationId, schoolId)}
        loadKey={`wt-patterns-${organizationId}-${schoolId}`}
        canManage={canManage}
        canRecordHistory={canRecordHistory}
        onChanged={() => setChanges((v) => v + 1)}
        advice={(rows) =>
          reassigned(campuses.eligible, rows).map((c) => (
            <Notice key={c.id} tone="warning">
              {c.name} has a newer assignment to this School. Earlier Campus patterns do not carry over to it, so School-wide working days apply in
              that period until it has its own pattern.
              {canManage && " Add and activate a pattern for it if it works differently. Retire an earlier record to reuse its code."}
            </Notice>
          ))
        }
        columns={[
          { header: "Pattern", cell: (p) => <span><span className="font-semibold text-heading">{p.name}</span><span className="block text-xs text-secondary">{`${p.pattern_code}, revision ${p.revision_number}`}</span></span> },
          { header: "Working days", cell: describePattern },
          { header: "Applies to", cell: (p) => <span>{campuses.name(p.campus_id)}{p.academic_year_id !== null && <span className="block text-xs text-secondary">{yearRows.find((y) => y.id === p.academic_year_id)?.name ?? `Year ${p.academic_year_id}`}</span>}</span> },
        ]}
        form={(row, onClose, onDone) => (
          <PatternForm organizationId={organizationId} schoolId={schoolId} row={row} campuses={campuses.eligible} campusName={campuses.name} years={yearRows} canRecordHistory={canRecordHistory} onClose={onClose} onDone={onDone} />
        )}
      />
      {/* Re-keyed after a change so a stale answer is never left on screen. */}
      <Resolution key={changes} organizationId={organizationId} schoolId={schoolId} campuses={campuses.eligible} />
    </div>
  );
}

export function SchoolShifts({ organizationId, schoolId, canManage, canRecordHistory }: Props) {
  const campuses = useCampuses(organizationId, schoolId);
  const forbidden = "You do not have permission to manage shifts for this School.";
  return (
    <div className="space-y-4">
      <Notice>
        Shift times are in {INSTITUTION_TIME_ZONE_LABEL}. On a working day, School-wide shifts and the Campus&apos;s own shifts apply together. A shift does not
        create a timetable or allocate anyone to it.
      </Notice>
      {!canManage && <Notice>You can view shifts. Changing them needs the academic management permission.</Notice>}
      <Register<SchoolShift>
        kind={{
          noun: "shift",
          Noun: "Shift",
          forbidden,
          activate: (r) => activateShift(organizationId, schoolId, r.id, r.row_version),
          retire: (r, to) => retireShift(organizationId, schoolId, r.id, r.row_version, to),
          voidRecord: (r, reason) => voidShift(organizationId, schoolId, r.id, r.row_version, reason),
        }}
        title="Shifts"
        description="Named operating hours, for the School or one Campus."
        load={() => listShifts(organizationId, schoolId)}
        loadKey={`wt-shifts-${organizationId}-${schoolId}`}
        canManage={canManage}
        canRecordHistory={canRecordHistory}
        advice={(rows) =>
          reassigned(campuses.eligible, rows).map((c) => (
            <Notice key={c.id} tone="warning">
              {c.name} has a newer assignment to this School. Earlier Campus shifts do not carry over to it, so School-wide shifts, or the default
              operating hours, apply in that period until it has its own shift.
              {canManage && " Add and activate a shift for it if its hours differ. Retire an earlier record to reuse its code."}
            </Notice>
          ))
        }
        columns={[
          { header: "Shift", cell: (s) => <span><span className="font-semibold text-heading">{s.name}</span><span className="block text-xs text-secondary">{`${s.shift_code}, revision ${s.revision_number}`}</span></span> },
          { header: "Hours", cell: (s) => `${s.start_time_local} – ${s.end_time_local}`, nowrap: true },
          { header: "Applies to", cell: (s) => campuses.name(s.campus_id) },
        ]}
        form={(row, onClose, onDone) => (
          <ShiftForm organizationId={organizationId} schoolId={schoolId} row={row} campuses={campuses.eligible} campusName={campuses.name} canRecordHistory={canRecordHistory} onClose={onClose} onDone={onDone} />
        )}
      />
    </div>
  );
}
