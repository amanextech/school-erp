"use client";

import { useState } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormField, Input, Notice, Pagination, PanelTabs, Section, TabPanel, type BadgeTone, type Column } from "@/design-system";
import {
  activateConfig,
  archiveConfig,
  createConfig,
  createUnit,
  getConfig,
  listBoards,
  listConfigs,
  listDepartments,
  updateConfig,
  updateUnit,
  type AcademicConfig,
  type ConfigDetail,
  type Department,
  type UnitKind,
  type UnitStatus,
} from "@/lib/api/academics";
import { todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { dayLabel } from "../trusts/legal-common";
import { RecordBadge } from "./common";
import { UnitForm, type Field } from "./unit-form";

const LIMIT = 20;
const FORBIDDEN = "You do not have permission to manage academic setup for this School.";

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
}

const period = (from: string | null, to: string | null) =>
  !from && !to ? "Whole configuration" : `${from ? `From ${dayLabel(from)}` : "Until"} ${to ? `${from ? "until " : ""}${dayLabel(to)} (excluded)` : ""}`.trim();

/** Where today (IST) falls in the configuration's own dates. Which configuration applies is the server's call. */
export function configTiming(c: AcademicConfig, now: Date = new Date()): { label: string; tone: BadgeTone } {
  if (c.status === "ARCHIVED") return { label: "Historical", tone: "grey" };
  if (c.status === "DRAFT") return { label: "Not yet active", tone: "amber" };
  const today = todayAtInstitution(now);
  if (today < c.effective_from) return { label: "Starts later", tone: "blue" };
  if (c.effective_to && today >= c.effective_to) return { label: "Period ended", tone: "grey" };
  return { label: "In its effective period", tone: "green" };
}

export function AcademicStructure({
  organizationId,
  schoolId,
  canManage,
  selected,
  onSelect: setSelected,
  onOpenProgression,
}: Props & { selected: number | null; onSelect: (configId: number | null) => void; onOpenProgression: () => void }) {
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const configs = useResource(() => listConfigs(organizationId, schoolId, LIMIT, offset), `structure-configs-${organizationId}-${schoolId}-${offset}-${version}`);
  const boards = useResource(() => listBoards(organizationId, schoolId), `structure-boards-${organizationId}-${schoolId}`);
  const boardName = (id: number | null) => {
    if (id === null) return "No board selected";
    const found = boards.resource.state === "ready" ? boards.resource.data.items.find((b) => b.id === id) : undefined;
    return found?.short_name ?? `Board #${id}`;
  };

  if (selected !== null) {
    return (
      <ConfigurationDetail
        key={selected}
        organizationId={organizationId}
        schoolId={schoolId}
        canManage={canManage}
        configId={selected}
        boardName={boardName}
        onOpen={setSelected}
        onOpenProgression={onOpenProgression}
        onBack={() => {
          setSelected(null);
          setVersion((v) => v + 1);
        }}
      />
    );
  }

  return (
    <Section title="Academic configurations" description="Open one to see and manage its levels, classes, sections and streams. New ones are started under Academic boards or Academic templates.">
      <ResourceView resource={configs.resource} onRetry={configs.retry} label="Loading configurations">
        {(page) =>
          page.items.length === 0 ? (
            <EmptyState title="No academic configuration yet">Select a board or use a template first.</EmptyState>
          ) : (
            <div className="space-y-3">
              <DataTable
                label="Configuration register"
                rows={page.items}
                rowKey={(c) => c.id}
                columns={[
                  { header: "Configuration", cell: (c) => <span className="text-left"><span className="font-medium text-heading">{c.name}</span><span className="block text-xs text-secondary">{c.config_code} · version {c.version_number}</span></span> },
                  { header: "Board", cell: (c) => boardName(c.source_board_id) },
                  { header: "Origin", cell: (c) => (c.source_template_version_id ? "From a template" : "Created directly") },
                  { header: "Effective", cell: (c) => period(c.effective_from, c.effective_to) },
                  { header: "Status", cell: (c) => <RecordBadge status={c.status} /> },
                  { header: "Structure", cell: (c) => (c.status === "ARCHIVED" || c.is_locked_for_history ? "Kept as history" : "Editable") },
                  { header: "Actions", align: "right", cell: (c) => <Button onClick={() => setSelected(c.id)} aria-label={`Open ${c.name} version ${c.version_number}`}>Open</Button> },
                ]}
              />
              <Pagination offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
            </div>
          )
        }
      </ResourceView>
    </Section>
  );
}

// --- One configuration -----------------------------------------------------

const KINDS: Record<UnitKind, { one: string; many: string }> = {
  levels: { one: "level", many: "Levels" },
  classes: { one: "class", many: "Classes" },
  sections: { one: "section", many: "Sections" },
  streams: { one: "stream", many: "Streams" },
};
type View = "overview" | UnitKind;
const VIEWS: { id: View; label: string }[] = [
  { id: "overview", label: "Structure overview" },
  { id: "levels", label: "Levels" },
  { id: "classes", label: "Classes" },
  { id: "sections", label: "Sections" },
  { id: "streams", label: "Streams" },
];

interface UnitRow {
  id: number;
  name: string;
  status: UnitStatus;
  row_version: number;
}

const DATES: Field[] = [
  { key: "effective_from", label: "Effective from", type: "date" },
  { key: "effective_to", label: "Effective to", type: "date", hint: "The first day it no longer applies" },
];
const ORDER: Field = { key: "display_order", label: "Display order", type: "number", required: true };

/** Offers active records, plus the one already linked so that editing never silently drops it. */
const choices = (rows: { id: number; name: string; status: string }[], current: number | null | undefined): [string, string][] =>
  rows.filter((r) => r.status === "ACTIVE" || r.id === current).map((r) => [String(r.id), r.status === "ACTIVE" ? r.name : `${r.name} (inactive)`]);

function fieldsFor(kind: UnitKind, detail: ConfigDetail, departments: Department[], row: Record<string, unknown> | null): Field[] {
  const current = (key: string) => (row?.[key] ?? null) as number | null;
  const code: Field = { key: `${kind === "classes" ? "class" : kind.slice(0, -1)}_code`, label: "Code", required: true, maxLength: 40, createOnly: true };
  const name: Field = { key: "name", label: "Name", required: true, maxLength: 160 };
  const department: Field = { key: "department_id", label: "Department", type: "select", numeric: true, options: choices(departments, current("department_id")) };
  if (kind === "levels") {
    const parents = detail.levels.filter((l) => l.id !== current("id"));
    return [code, name, { key: "parent_level_id", label: "Parent level", type: "select", numeric: true, options: choices(parents, current("parent_level_id")) }, ORDER, ...DATES];
  }
  if (kind === "classes") {
    return [
      code,
      name,
      { key: "level_id", label: "Level", type: "select", numeric: true, options: choices(detail.levels, current("level_id")) },
      department,
      ORDER,
      ...DATES,
      { key: "allows_streams", label: "Sections may belong to a stream", type: "checkbox" },
    ];
  }
  if (kind === "streams") return [code, name, department, ORDER];
  const classes = detail.classes.filter((c) => c.status === "ACTIVE");
  return [
    { key: "class_id", label: "Class", type: "select", numeric: true, required: true, createOnly: true, options: choices(classes, null) },
    code,
    name,
    { key: "stream_id", label: "Stream", type: "select", numeric: true, options: choices(detail.streams, current("stream_id")), hint: "Only for a class that allows streams" },
    { key: "capacity", label: "Section capacity", type: "number", hint: "The size of the section itself, not the annual seat plan" },
    ORDER,
    ...DATES,
  ];
}

function ConfigurationDetail({
  organizationId,
  schoolId,
  canManage,
  configId,
  boardName,
  onBack,
  onOpen,
  onOpenProgression,
}: Props & {
  configId: number;
  boardName: (id: number | null) => string;
  onBack: () => void;
  onOpen: (configId: number) => void;
  onOpenProgression: () => void;
}) {
  const [view, setView] = useState<View>("overview");
  const [asOfInput, setAsOfInput] = useState("");
  const [asOf, setAsOf] = useState("");
  const [editing, setEditing] = useState<{ kind: UnitKind; row: UnitRow | null } | null>(null);
  const [toggling, setToggling] = useState<{ kind: UnitKind; row: UnitRow } | null>(null);
  const [dialog, setDialog] = useState<"details" | "version" | "activate" | "archive" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const detail = useResource(() => getConfig(organizationId, schoolId, configId, asOf || undefined), `config-${organizationId}-${schoolId}-${configId}-${asOf}`);
  const departments = useResource(() => listDepartments(organizationId, schoolId), `config-departments-${organizationId}-${schoolId}`);
  const departmentList = departments.resource.state === "ready" ? departments.resource.data.items : [];
  // In place, so that an open dialog keeps the server's refusal on screen.
  const refresh = () => {
    void detail.reload();
    void departments.reload();
  };
  const close = () => {
    setEditing(null);
    setToggling(null);
    setDialog(null);
  };
  const done = (message: string) => {
    close();
    setNotice(message);
    refresh();
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <Button onClick={onBack}>Back to all configurations</Button>
        <Button onClick={onOpenProgression}>Progression rules</Button>
      </div>
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={detail.resource} onRetry={detail.retry} label="Loading configuration">
        {(data) => {
          const { config } = data;
          const archived = config.status === "ARCHIVED";
          const locked = archived || config.is_locked_for_history;
          const manageable = canManage && !archived && !asOf;
          const editable = canManage && !locked && !asOf;
          const timing = configTiming(config);
          const nameIn = (rows: { id: number; name: string }[], id: number | null) =>
            id === null ? "—" : (rows.find((r) => r.id === id)?.name ?? "Not shown on this date");
          // The name recorded when the unit was linked is what history shows; a later rename is only noted.
          const departmentOf = (row: { department_id: number | null; department_name_snapshot: string | null }) => {
            const now = departmentList.find((d) => d.id === row.department_id)?.name;
            const recorded = row.department_name_snapshot;
            if (row.department_id === null) return "—";
            if (!recorded) return now ?? `Department #${row.department_id}`;
            return !locked && now && now !== recorded ? `${recorded} (now ${now})` : recorded;
          };

          const actions = <T extends UnitRow>(kind: UnitKind): Column<T>[] => [
            { header: "Status", cell: (r) => <RecordBadge status={r.status} /> },
            {
              header: "Actions",
              align: "right",
              cell: (r) =>
                editable ? (
                  <span className="flex flex-wrap justify-end gap-2">
                    <Button onClick={() => setEditing({ kind, row: r })} aria-label={`Edit ${KINDS[kind].one} ${r.name}`}>Edit</Button>
                    <Button onClick={() => setToggling({ kind, row: r })} aria-label={`${r.status === "ACTIVE" ? "Deactivate" : "Reactivate"} ${KINDS[kind].one} ${r.name}`}>
                      {r.status === "ACTIVE" ? "Deactivate" : "Reactivate"}
                    </Button>
                  </span>
                ) : (
                  <span className="text-xs text-secondary">Read only</span>
                ),
            },
          ];
          const named = <T extends UnitRow>(header: string, code: (r: T) => string): Column<T> => ({
            header,
            cell: (r) => <span className="text-left"><span className="font-medium text-heading">{r.name}</span><span className="block text-xs text-secondary">{code(r)}</span></span>,
          });
          const unitSection = <T extends UnitRow>(kind: UnitKind, rows: T[], columns: Column<T>[]) => (
            <Section
              title={KINDS[kind].many}
              actions={editable ? <Button variant="primary" onClick={() => setEditing({ kind, row: null })}>Add {KINDS[kind].one}</Button> : undefined}
            >
              {rows.length === 0 ? (
                <EmptyState title={`No ${KINDS[kind].many.toLowerCase()}`}>Nothing to show for this configuration{asOf ? " on that date" : ""}.</EmptyState>
              ) : (
                <DataTable label={KINDS[kind].many} rows={rows} rowKey={(r) => r.id} columns={[...columns, ...actions<T>(kind)]} />
              )}
            </Section>
          );

          return (
            <div className="space-y-4">
              <Section
                title={`${config.name} · version ${config.version_number}`}
                actions={
                  canManage ? (
                    <span className="flex flex-wrap gap-2">
                      {manageable && <Button onClick={() => setDialog("details")}>Edit details</Button>}
                      {!asOf && <Button onClick={() => setDialog("version")}>Create new version</Button>}
                      {manageable && config.status === "DRAFT" && <Button onClick={() => setDialog("activate")}>Activate</Button>}
                      {manageable && <Button variant="danger" onClick={() => setDialog("archive")}>Archive</Button>}
                    </span>
                  ) : undefined
                }
              >
                <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
                  {[
                    ["Code", config.config_code],
                    ["Board", boardName(config.source_board_id)],
                    ["Origin", config.source_template_version_id ? "Copied from a template; later template changes do not reach it" : "Created directly"],
                    ["Effective", period(config.effective_from, config.effective_to)],
                  ].map(([term, text]) => (
                    <div key={term}>
                      <dt className="text-xs font-semibold uppercase tracking-wide text-secondary">{term}</dt>
                      <dd>{text}</dd>
                    </div>
                  ))}
                  <div>
                    <dt className="text-xs font-semibold uppercase tracking-wide text-secondary">Status</dt>
                    <dd className="flex flex-wrap gap-2">
                      <RecordBadge status={config.status} />
                      <Badge tone={timing.tone}>{timing.label}</Badge>
                    </dd>
                  </div>
                </dl>
              </Section>

              {!canManage && <Notice>You can view this configuration. Changing it needs the academic management permission.</Notice>}
              {locked && (
                <Notice tone="warning">
                  {archived ? "This configuration is archived and read-only." : "An academic year has used this configuration, so its levels, classes, sections and streams are kept as history."}{" "}
                  To change the structure, create a new version.
                </Notice>
              )}

              <form
                className="flex flex-wrap items-end gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  setAsOf(asOfInput);
                }}
              >
                <FormField label="View the structure as of" optional hint="Read-only. Levels, classes and sections are limited to that date.">
                  {(p) => <Input {...p} type="date" value={asOfInput} onChange={(e) => setAsOfInput(e.target.value)} />}
                </FormField>
                <Button type="submit" disabled={!asOfInput}>Show that date</Button>
                {asOf && (
                  <Button
                    onClick={() => {
                      setAsOf("");
                      setAsOfInput("");
                    }}
                  >
                    Show everything
                  </Button>
                )}
              </form>
              {asOf && <Notice>Showing the structure as of {dayLabel(asOf)}. Clear the date to make changes.</Notice>}

              <PanelTabs label="Configuration contents" idPrefix="structure" tabs={VIEWS} value={view} onChange={setView} />
              <TabPanel idPrefix="structure" id={view}>
                {view === "overview" && <Overview detail={data} departmentOf={departmentOf} />}
                {view === "levels" &&
                  unitSection("levels", data.levels, [
                    named("Level", (l) => l.level_code),
                    { header: "Parent level", cell: (l) => nameIn(data.levels, l.parent_level_id) },
                    { header: "Effective", cell: (l) => period(l.effective_from, l.effective_to) },
                  ])}
                {view === "classes" &&
                  unitSection("classes", data.classes, [
                    named("Class", (c) => c.class_code),
                    { header: "Level", cell: (c) => nameIn(data.levels, c.level_id) },
                    { header: "Department", cell: departmentOf },
                    { header: "Streams", cell: (c) => (c.allows_streams ? "Allowed" : "Not used") },
                    { header: "Effective", cell: (c) => period(c.effective_from, c.effective_to) },
                  ])}
                {view === "sections" &&
                  unitSection("sections", data.sections, [
                    named("Section", (s) => s.section_code),
                    { header: "Class", cell: (s) => nameIn(data.classes, s.class_id) },
                    { header: "Stream", cell: (s) => nameIn(data.streams, s.stream_id) },
                    { header: "Capacity", cell: (s) => s.capacity ?? "—" },
                    { header: "Effective", cell: (s) => period(s.effective_from, s.effective_to) },
                  ])}
                {view === "streams" &&
                  unitSection("streams", data.streams, [named("Stream", (s) => s.stream_code), { header: "Department", cell: departmentOf }])}
              </TabPanel>

              {editing && (
                <UnitForm
                  title={editing.row ? `Edit ${KINDS[editing.kind].one} ${editing.row.name}` : `Add ${KINDS[editing.kind].one}`}
                  submitLabel={editing.row ? "Save changes" : `Add ${KINDS[editing.kind].one}`}
                  note={`Configuration: ${config.name}, version ${config.version_number}.`}
                  fields={fieldsFor(editing.kind, data, departmentList, editing.row as Record<string, unknown> | null)}
                  record={editing.row}
                  defaults={{ display_order: 1 }}
                  forbidden={FORBIDDEN}
                  save={(values) =>
                    editing.row
                      ? updateUnit(organizationId, schoolId, configId, editing.kind, editing.row.id, editing.row.row_version, values)
                      : createUnit(organizationId, schoolId, configId, editing.kind, values)
                  }
                  onSaved={(unit) => done(`${KINDS[editing.kind].one[0].toUpperCase()}${KINDS[editing.kind].one.slice(1)} ${unit.name} saved.`)}
                  onReload={() => {
                    close();
                    refresh();
                  }}
                  onClose={close}
                />
              )}
              {toggling && (
                <ConfirmDialog
                  title={`${toggling.row.status === "ACTIVE" ? "Deactivate" : "Reactivate"} ${KINDS[toggling.kind].one}`}
                  confirmLabel={`${toggling.row.status === "ACTIVE" ? "Deactivate" : "Reactivate"} ${KINDS[toggling.kind].one}`}
                  danger={toggling.row.status === "ACTIVE"}
                  action={() =>
                    updateUnit(organizationId, schoolId, configId, toggling.kind, toggling.row.id, toggling.row.row_version, {
                      status: toggling.row.status === "ACTIVE" ? "INACTIVE" : "ACTIVE",
                    })
                  }
                  forbidden={FORBIDDEN}
                  onDone={() => done(`${toggling.row.name} ${toggling.row.status === "ACTIVE" ? "deactivated" : "reactivated"}.`)}
                  onClose={close}
                  onConflict={refresh}
                >
                  <strong>{toggling.row.name}</strong>:{" "}
                  {toggling.row.status === "ACTIVE"
                    ? "It stays on record with everything linked to it, and cannot be newly linked until reactivated. Nothing is moved or deleted."
                    : "It can be linked to again."}
                </ConfirmDialog>
              )}

              {dialog === "details" && (
                <UnitForm
                  title="Edit configuration details"
                  submitLabel="Save changes"
                  fields={[
                    { key: "name", label: "Name", required: true, maxLength: 160 },
                    ...(config.is_locked_for_history ? [] : [{ key: "effective_from", label: "Effective from", type: "date" as const, required: true }]),
                    { key: "effective_to", label: "Effective to", type: "date", hint: "The first day it no longer applies" },
                  ]}
                  record={config}
                  note={config.is_locked_for_history ? "The start date of a configuration in use cannot change." : undefined}
                  forbidden={FORBIDDEN}
                  save={(values) => updateConfig(organizationId, schoolId, configId, config.row_version, values)}
                  onSaved={(c) => done(`Configuration ${c.name} updated.`)}
                  onReload={() => {
                    close();
                    refresh();
                  }}
                  onClose={close}
                />
              )}
              {dialog === "version" && (
                <UnitForm
                  title={`New version of ${config.config_code}`}
                  submitLabel="Create new version"
                  note="The new draft starts as a copy of this structure. This version is not changed."
                  fields={[
                    { key: "name", label: "Name", required: true, maxLength: 160 },
                    { key: "effective_from", label: "Effective from", type: "date", required: true },
                    { key: "effective_to", label: "Effective to", type: "date", hint: "The first day it no longer applies" },
                  ]}
                  defaults={{ name: config.name, effective_from: todayAtInstitution() }}
                  forbidden={FORBIDDEN}
                  save={(values) =>
                    createConfig(organizationId, schoolId, {
                      config_code: config.config_code,
                      name: String(values.name),
                      effective_from: String(values.effective_from),
                      effective_to: values.effective_to === null ? null : String(values.effective_to),
                      source_config_id: config.id,
                      source_board_id: null,
                    })
                  }
                  onSaved={(c) => onOpen(c.id)}
                  onClose={close}
                />
              )}
              {(dialog === "activate" || dialog === "archive") && (
                <ConfirmDialog
                  title={dialog === "activate" ? "Activate configuration" : "Archive configuration"}
                  confirmLabel={dialog === "activate" ? "Activate configuration" : "Archive configuration"}
                  danger={dialog === "archive"}
                  action={() => (dialog === "activate" ? activateConfig : archiveConfig)(organizationId, schoolId, configId, config.row_version)}
                  forbidden={FORBIDDEN}
                  onDone={(c) => done(`Configuration ${c.name} ${c.status === "ACTIVE" ? "activated" : "archived"}.`)}
                  onClose={close}
                  onConflict={refresh}
                >
                  {dialog === "activate" ? (
                    <>Academic years can use <strong>{config.name}</strong> once it is active. It cannot be returned to draft.</>
                  ) : (
                    <>
                      <strong>{config.name}</strong> and its structure become read-only and cannot be restored. An active academic year
                      that uses it prevents this. Academic years and other records are not changed.
                    </>
                  )}
                </ConfirmDialog>
              )}
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}

/** Levels (with their parent levels), the classes in each, their sections, and the configuration's streams. */
function Overview({
  detail,
  departmentOf,
}: {
  detail: ConfigDetail;
  departmentOf: (row: { department_id: number | null; department_name_snapshot: string | null }) => string;
}) {
  const { levels, classes, sections, streams } = detail;
  const inactive = (status: string) => (status === "ACTIVE" ? "" : " (inactive)");
  const shownLevels = new Set(levels.map((l) => l.id));
  const classList = (rows: ConfigDetail["classes"]) => (
    <ul className="space-y-1 pl-4">
      {rows.map((c) => {
        const own = sections.filter((s) => s.class_id === c.id);
        return (
          <li key={c.id}>
            <span className="font-medium text-heading">{c.name}{inactive(c.status)}</span>
            {c.department_id !== null && <span className="text-secondary"> · {departmentOf(c)}</span>}
            <span className="block text-secondary">
              Sections:{" "}
              {own.length === 0
                ? "none"
                : own
                    .map((s) => {
                      const stream = streams.find((x) => x.id === s.stream_id);
                      return `${s.name}${stream ? ` (${stream.name})` : ""}${inactive(s.status)}`;
                    })
                    .join(", ")}
            </span>
          </li>
        );
      })}
    </ul>
  );
  const branch = (parent: number | null) => (
    <ul className={parent === null ? "space-y-3" : "mt-2 space-y-3 pl-4"}>
      {levels
        .filter((l) => (parent === null ? l.parent_level_id === null || !shownLevels.has(l.parent_level_id) : l.parent_level_id === parent))
        .map((l) => (
          <li key={l.id}>
            <p className="font-semibold text-heading">{l.name}{inactive(l.status)}</p>
            {classList(classes.filter((c) => c.level_id === l.id))}
            {branch(l.id)}
          </li>
        ))}
    </ul>
  );
  const loose = classes.filter((c) => c.level_id === null || !shownLevels.has(c.level_id));

  return (
    <Section title="Structure overview">
      {levels.length === 0 && classes.length === 0 && streams.length === 0 ? (
        <EmptyState title="No structure yet">This configuration has no levels, classes or streams to show.</EmptyState>
      ) : (
        <div className="space-y-4 text-sm">
          {branch(null)}
          {loose.length > 0 && (
            <div>
              <p className="font-semibold text-heading">Classes without a level</p>
              {classList(loose)}
            </div>
          )}
          <p>
            <span className="font-semibold text-heading">Streams of this configuration: </span>
            {streams.length === 0 ? "none" : streams.map((s) => `${s.name}${inactive(s.status)}`).join(", ")}
          </p>
        </div>
      )}
    </Section>
  );
}
