"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  PanelTabs,
  Select,
  TabPanel,
} from "@/design-system";
import {
  assignCampus,
  cancelAssignment,
  endAssignment,
  listAssignments,
  type CampusAssignment,
} from "@/lib/api/campus-assignments";
import { listCampuses } from "@/lib/api/campuses";
import type { ApiResult } from "@/lib/api/client";
import type { Campus } from "@/lib/api/organizations";
import { formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";
import { listShifts, listWorkingPatterns, type EffectiveRecord } from "@/lib/api/working-patterns";

export type AssignmentKind = "current" | "scheduled" | "ended" | "cancelled";

export interface AssignmentSets {
  current: CampusAssignment[];
  scheduled: CampusAssignment[];
  history: { row: CampusAssignment; kind: "ended" | "cancelled" }[];
}

const KIND_LABEL: Record<AssignmentKind, string> = {
  current: "Current",
  scheduled: "Scheduled",
  ended: "Ended",
  cancelled: "Cancelled",
};
const KIND_TONE: Record<AssignmentKind, "green" | "blue" | "grey" | "red" | "amber"> = {
  current: "green",
  scheduled: "blue",
  ended: "grey",
  cancelled: "red",
};

/**
 * Current, scheduled, ended and cancelled assignments. The server decides which is which (`timeframe`); nothing
 * here compares dates.
 */
export async function fetchAssignmentSets(
  organizationId: number,
  scope: { schoolId?: number; campusId?: number },
): Promise<ApiResult<AssignmentSets>> {
  const base = { school_id: scope.schoolId, campus_id: scope.campusId, limit: 100 };
  const [current, future, historical, cancelled] = await Promise.all([
    listAssignments(organizationId, { ...base, status: "ACTIVE", timeframe: "CURRENT" }),
    listAssignments(organizationId, { ...base, status: "ACTIVE", timeframe: "FUTURE" }),
    listAssignments(organizationId, { ...base, status: "ACTIVE", timeframe: "HISTORICAL" }),
    listAssignments(organizationId, { ...base, status: "CANCELLED" }),
  ]);
  for (const r of [current, future, historical, cancelled]) if (!r.ok) return r;
  if (!current.ok || !future.ok || !historical.ok || !cancelled.ok) return current as ApiResult<never>;
  const history = [
    ...historical.data.items.map((row) => ({ row, kind: "ended" as const })),
    ...cancelled.data.items.map((row) => ({ row, kind: "cancelled" as const })),
  ].sort((a, b) => b.row.starts_on.localeCompare(a.row.starts_on) || b.row.id - a.row.id);
  return { ok: true, data: { current: current.data.items, scheduled: future.data.items, history } } as ApiResult<AssignmentSets>;
}

type Names = Map<number, string>;
type Dialog =
  | { kind: "assign" }
  | { kind: "end"; row: CampusAssignment }
  | { kind: "cancel"; row: CampusAssignment }
  | null;

/** Current / Scheduled / History tabs of the assignments in `scope`, with the actions the caller may take. */
export function AssignmentSections({
  organizationId,
  scope,
  schoolNames,
  campusNames,
  canManage,
  canAssign,
  refreshKey,
  onChanged,
  lockedSchool,
  lockedCampus,
}: {
  organizationId: number;
  scope: { schoolId?: number; campusId?: number };
  schoolNames: Names;
  campusNames: Names;
  /** May this caller end or cancel assignments of the given School? (The server decides again.) */
  canManage: (schoolId: number) => boolean;
  /** May this caller start a new assignment from here? */
  canAssign: boolean;
  refreshKey: number;
  onChanged: (message: string) => void;
  lockedSchool?: number;
  lockedCampus?: number;
}) {
  const [tab, setTab] = useState<"current" | "scheduled" | "history">("current");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [version, setVersion] = useState(0);
  const { resource, retry } = useResource(
    () => fetchAssignmentSets(organizationId, scope),
    `assignments-${organizationId}-${scope.schoolId ?? "all"}-${scope.campusId ?? "all"}-${refreshKey}-${version}`,
  );

  function done(message: string) {
    setDialog(null);
    setVersion((v) => v + 1);
    onChanged(message);
  }

  return (
    <div className="space-y-3">
      {canAssign && (
        <div>
          <Button onClick={() => setDialog({ kind: "assign" })}>Assign campus</Button>
        </div>
      )}
      <ResourceView resource={resource} onRetry={retry} label="Loading campus assignments">
        {(sets) => {
          const sharedCampuses = sharedIn(sets);
          const tabs = [
            { id: "current" as const, label: `Current (${sets.current.length})` },
            { id: "scheduled" as const, label: `Scheduled (${sets.scheduled.length})` },
            { id: "history" as const, label: `History (${sets.history.length})` },
          ];
          const rows: { row: CampusAssignment; kind: AssignmentKind }[] =
            tab === "current"
              ? sets.current.map((row) => ({ row, kind: "current" }))
              : tab === "scheduled"
                ? sets.scheduled.map((row) => ({ row, kind: "scheduled" }))
                : sets.history;
          return (
            <>
              <PanelTabs label="Campus assignment sections" idPrefix="asg" tabs={tabs} value={tab} onChange={setTab} />
              <TabPanel idPrefix="asg" id={tab}>
                {rows.length === 0 ? (
                  <EmptyState title={emptyTitle(tab)}>{emptyText(tab)}</EmptyState>
                ) : (
                  <DataTable<{ row: CampusAssignment; kind: AssignmentKind }>
                    label={`${tab === "history" ? "Assignment history" : tab === "current" ? "Current assignments" : "Scheduled assignments"}`}
                    rows={rows}
                    rowKey={(r) => r.row.id}
                    columns={[
                      ...(lockedSchool === undefined
                        ? [{ header: "School", cell: (r: { row: CampusAssignment }) => schoolNames.get(r.row.school_id) ?? `School ${r.row.school_id}` }]
                        : []),
                      ...(lockedCampus === undefined
                        ? [
                            {
                              header: "Campus",
                              cell: (r: { row: CampusAssignment }) => (
                                <span>
                                  {campusNames.get(r.row.campus_id) ?? `Campus ${r.row.campus_id}`}{" "}
                                  {sharedCampuses.has(r.row.campus_id) && <Badge tone="amber">Shared</Badge>}
                                </span>
                              ),
                            },
                          ]
                        : []),
                      { header: "From", cell: (r) => formatDate(r.row.starts_on), nowrap: true },
                      { header: "Until", cell: (r) => (r.row.ends_on ? formatDate(r.row.ends_on) : "Open-ended"), nowrap: true },
                      { header: "Status", cell: (r) => <Badge tone={KIND_TONE[r.kind]}>{KIND_LABEL[r.kind]}</Badge> },
                      {
                        header: "Action",
                        cell: (r) => {
                          const manage = canManage(r.row.school_id);
                          const label = `${campusNames.get(r.row.campus_id) ?? `Campus ${r.row.campus_id}`}, ${schoolNames.get(r.row.school_id) ?? `School ${r.row.school_id}`}`;
                          if (!manage || (r.kind !== "current" && r.kind !== "scheduled")) {
                            return <span className="text-secondary">{r.kind === "ended" || r.kind === "cancelled" ? "Read-only" : "—"}</span>;
                          }
                          return (
                            <div className="flex flex-wrap gap-2">
                              <Button variant="secondary" aria-label={`End assignment ${label}`} onClick={() => setDialog({ kind: "end", row: r.row })}>
                                End
                              </Button>
                              {r.kind === "scheduled" && (
                                <Button variant="secondary" aria-label={`Cancel assignment ${label}`} onClick={() => setDialog({ kind: "cancel", row: r.row })}>
                                  Cancel
                                </Button>
                              )}
                            </div>
                          );
                        },
                      },
                    ]}
                  />
                )}
              </TabPanel>
            </>
          );
        }}
      </ResourceView>

      {dialog?.kind === "assign" && (
        <AssignDialog
          organizationId={organizationId}
          schoolId={lockedSchool}
          campusId={lockedCampus}
          schoolNames={schoolNames}
          onClose={() => setDialog(null)}
          onDone={() => done("Campus assigned.")}
        />
      )}
      {dialog?.kind === "end" && (
        <EndDialog
          organizationId={organizationId}
          row={dialog.row}
          names={{ school: schoolNames.get(dialog.row.school_id), campus: campusNames.get(dialog.row.campus_id) }}
          onClose={() => setDialog(null)}
          onDone={() => done("Assignment ended.")}
        />
      )}
      {dialog?.kind === "cancel" && (
        <CancelDialog
          organizationId={organizationId}
          row={dialog.row}
          names={{ school: schoolNames.get(dialog.row.school_id), campus: campusNames.get(dialog.row.campus_id) }}
          onClose={() => setDialog(null)}
          onDone={() => done("Assignment cancelled.")}
        />
      )}
    </div>
  );
}

/** Campuses used by more than one School now or in the future, within the loaded rows. */
function sharedIn(sets: AssignmentSets): Set<number> {
  const schools = new Map<number, Set<number>>();
  for (const row of [...sets.current, ...sets.scheduled]) {
    const set = schools.get(row.campus_id) ?? new Set<number>();
    set.add(row.school_id);
    schools.set(row.campus_id, set);
  }
  return new Set([...schools].filter(([, s]) => s.size > 1).map(([id]) => id));
}

const emptyTitle = (tab: string) =>
  tab === "current" ? "No current assignments" : tab === "scheduled" ? "No scheduled assignments" : "No assignment history";
const emptyText = (tab: string) =>
  tab === "current"
    ? "No campus is in use right now."
    : tab === "scheduled"
      ? "No campus assignment starts in the future."
      : "No assignment has ended or been cancelled.";

/**
 * SCH-FE-027-R2: Campus working patterns and shifts stay with the assignment they were set up under. Silent only
 * once the server has confirmed there is none; a caller who cannot read them still gets the general warning.
 */
function ReconfigureWarning({ organizationId, row }: { organizationId: number; row: CampusAssignment }) {
  const { resource } = useResource(async () => {
    const [patterns, shifts] = await Promise.all([listWorkingPatterns(organizationId, row.school_id), listShifts(organizationId, row.school_id)]);
    if (!patterns.ok) return patterns;
    if (!shifts.ok) return shifts;
    const today = todayAtInstitution();
    const under = (items: EffectiveRecord[]) =>
      items.filter((r) => r.assignment_id === row.id && r.status !== "CANCELLED" && (r.effective_to === null || r.effective_to > today)).length;
    return { ok: true as const, data: { patterns: under(patterns.data.items), shifts: under(shifts.data.items) } };
  }, `reconfigure-${organizationId}-${row.id}`);
  const found = resource.state === "ready" ? resource.data : null;
  if (found && !found.patterns && !found.shifts) return null;
  const counted = found
    ? [
        [found.patterns, "working pattern"],
        [found.shifts, "shift"],
      ]
        .filter(([n]) => n)
        .map(([n, noun]) => `${n} ${noun}${n === 1 ? "" : "s"}`)
        .join(" and ")
    : "";
  const one = found && found.patterns + found.shifts === 1;
  return (
    <Notice tone="warning">
      {found
        ? `${counted} ${one ? "is" : "are"} set up under this assignment. ${one ? "It is" : "They are"} kept as history, not deleted.`
        : "Any Campus working patterns and shifts set up under this assignment are kept as history, not deleted."}{" "}
      A new assignment, including one recorded again to correct a mistake, does not inherit them: they have to be configured again.
    </Notice>
  );
}

function AssignDialog({
  organizationId,
  schoolId,
  campusId,
  schoolNames,
  onClose,
  onDone,
}: {
  organizationId: number;
  schoolId?: number;
  campusId?: number;
  schoolNames: Names;
  onClose: () => void;
  onDone: () => void;
}) {
  const { pending, failure, run } = useAction();
  const [school, setSchool] = useState(schoolId ? String(schoolId) : "");
  const [campus, setCampus] = useState(campusId ? String(campusId) : "");
  const [starts, setStarts] = useState("");
  const [ends, setEnds] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const campuses = useResource(
    () => listCampuses(organizationId, { status: "ACTIVE", limit: 100, offset: 0 }),
    `assign-campuses-${organizationId}`,
  );
  const users = useResource(
    () => (campus ? listAssignments(organizationId, { campus_id: Number(campus), status: "ACTIVE", timeframe: "CURRENT" }) : Promise.resolve({ ok: true as const, data: { items: [], total: 0, limit: 100, offset: 0 } })),
    `assign-users-${organizationId}-${campus}`,
  );
  const others =
    users.resource.state === "ready"
      ? [...new Set(users.resource.data.items.filter((a) => String(a.school_id) !== school).map((a) => a.school_id))]
      : [];

  async function submit() {
    const next: Record<string, string> = {};
    if (!school) next.school = "Choose the school.";
    if (!campus) next.campus = "Choose the campus.";
    if (!starts) next.starts = "Enter the date the school starts using the campus.";
    setErrors(next);
    if (Object.keys(next).length) return;
    const result = await run(() =>
      assignCampus(organizationId, Number(school), { campus_id: Number(campus), starts_on: starts, ends_on: ends || null }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Assign campus" submitLabel="Assign campus" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        This links an existing campus to a school for a period. The campus record itself is not copied or changed.
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to assign this campus." />
      {schoolId === undefined && (
        <FormField label="School" error={errors.school}>
          {(props) => (
            <Select {...props} value={school} onChange={(e) => setSchool(e.target.value)}>
              <option value="">Choose a school</option>
              {[...schoolNames].map(([id, name]) => (
                <option key={id} value={id}>{name}</option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      {campusId === undefined && (
        <FormField label="Campus" error={errors.campus}>
          {(props) => (
            <Select {...props} value={campus} onChange={(e) => setCampus(e.target.value)}>
              <option value="">Choose a campus</option>
              {campuses.resource.state === "ready" &&
                campuses.resource.data.items.map((c: Campus) => (
                  <option key={c.id} value={c.id}>{c.name}{c.campus_code ? ` (${c.campus_code})` : ""}</option>
                ))}
            </Select>
          )}
        </FormField>
      )}
      {others.length > 0 && (
        <Notice tone="info">
          This campus is already used by {others.map((id) => schoolNames.get(id) ?? `School ${id}`).join(", ")}. It will
          be shared; the campus record stays single.
        </Notice>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Starts on" error={errors.starts}>
          {(props) => <Input {...props} type="date" value={starts} onChange={(e) => setStarts(e.target.value)} />}
        </FormField>
        <FormField label="Ends on" optional hint="The first day the school no longer uses it. Leave blank if open-ended.">
          {(props) => <Input {...props} type="date" value={ends} onChange={(e) => setEnds(e.target.value)} />}
        </FormField>
      </div>
    </FormDialog>
  );
}

function EndDialog({
  organizationId,
  row,
  names,
  onClose,
  onDone,
}: {
  organizationId: number;
  row: CampusAssignment;
  names: { school?: string; campus?: string };
  onClose: () => void;
  onDone: () => void;
}) {
  const { pending, failure, run } = useAction();
  const [ends, setEnds] = useState("");
  const [error, setError] = useState<string | undefined>();
  async function submit() {
    if (!ends) {
      setError("Enter the end date.");
      return;
    }
    setError(undefined);
    const result = await run(() =>
      endAssignment(organizationId, row.school_id, row.id, { ends_on: ends, expected_row_version: row.row_version }),
    );
    if (result?.ok) onDone();
  }
  return (
    <FormDialog title="End assignment" submitLabel="End assignment" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        {names.school ?? "The school"} will stop using {names.campus ?? "the campus"} from the date you give. The
        assignment stays in the history and the campus record is not changed. An end date can only be moved earlier.
      </p>
      <ReconfigureWarning organizationId={organizationId} row={row} />
      <ActionError failure={failure} forbidden="You do not have permission to end this assignment." />
      <FormField label="End date" hint="The first day the school no longer uses the campus." error={error}>
        {(props) => <Input {...props} type="date" value={ends} onChange={(e) => setEnds(e.target.value)} />}
      </FormField>
    </FormDialog>
  );
}

function CancelDialog({
  organizationId,
  row,
  names,
  onClose,
  onDone,
}: {
  organizationId: number;
  row: CampusAssignment;
  names: { school?: string; campus?: string };
  onClose: () => void;
  onDone: () => void;
}) {
  const { pending, failure, run } = useAction();
  async function submit() {
    const result = await run(() => cancelAssignment(organizationId, row.school_id, row.id, { expected_row_version: row.row_version }));
    if (result?.ok) onDone();
  }
  return (
    <FormDialog title="Cancel assignment" submitLabel="Cancel assignment" cancelLabel="Keep assignment" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Cancelling voids the planned assignment of {names.campus ?? "the campus"} to {names.school ?? "the school"}. It
        is kept in the history as cancelled, not deleted, and the campus record is not changed. Only an assignment that
        has not yet started can be cancelled.
      </p>
      <ReconfigureWarning organizationId={organizationId} row={row} />
      <ActionError failure={failure} forbidden="You do not have permission to cancel this assignment." />
    </FormDialog>
  );
}
