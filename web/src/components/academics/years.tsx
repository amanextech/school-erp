"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Pagination, Section, Select } from "@/design-system";
import {
  createYear,
  listConfigs,
  listYears,
  transitionYear,
  updateYear,
  type AcademicConfig,
  type AcademicYear,
  type YearAction,
  type YearFields,
} from "@/lib/api/academics";
import { INSTITUTION_TIME_ZONE, INSTITUTION_TIME_ZONE_LABEL } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { dayLabel } from "../trusts/legal-common";
import { RecordBadge, yearEffect } from "./common";

const LIMIT = 20;

const ACTIONS: Record<YearAction, { label: string; done: string; danger?: boolean; text: string }> = {
  ACTIVATE: { label: "Activate", done: "activated", text: "Its calendar starts to decide working days for its dates, and its academic configuration is locked as history. It cannot be returned to draft." },
  CLOSE: { label: "Close", done: "closed", danger: true, text: "The year, its terms and its calendar become read-only. It cannot be reopened." },
  ARCHIVE: { label: "Archive", done: "archived", danger: true, text: "The year is kept as a read-only record. It cannot be restored or deleted." },
};

const actionsFor = (status: AcademicYear["status"]): YearAction[] =>
  status === "DRAFT" ? ["ACTIVATE", "ARCHIVE"] : status === "ACTIVE" ? ["CLOSE"] : status === "CLOSED" ? ["ARCHIVE"] : [];

export function AcademicYears({
  organizationId,
  schoolId,
  canManage,
  onOpenCalendar,
}: {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
  onOpenCalendar: (yearId: number) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<AcademicYear | "new" | null>(null);
  const [transition, setTransition] = useState<{ year: AcademicYear; action: YearAction } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const years = useResource(() => listYears(organizationId, schoolId, LIMIT, offset), `years-${organizationId}-${schoolId}-${offset}-${version}`);
  const configs = useResource(() => listConfigs(organizationId, schoolId), `year-configs-${organizationId}-${schoolId}-${version}`);
  const configList = configs.resource.state === "ready" ? configs.resource.data.items : [];
  const configName = (id: number | null) => (id === null ? "Not chosen" : (configList.find((c) => c.id === id)?.name ?? `Configuration #${id}`));
  const reload = (message: string) => {
    setNotice(message);
    setVersion((v) => v + 1);
  };

  return (
    <div className="space-y-4">
      {!canManage && <Notice>You can view academic years. Changing them needs the academic calendar permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <Section
        title="Academic years"
        description={`Dates are calendar dates in ${INSTITUTION_TIME_ZONE_LABEL}. Only one academic year can be in effect on any date. Closed and archived years are read-only.`}
        actions={canManage ? <Button variant="primary" onClick={() => setEditing("new")}>Add academic year</Button> : undefined}
      >
        <ResourceView resource={years.resource} onRetry={years.retry} label="Loading academic years">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No academic years yet">No academic year is recorded for this School.</EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Academic years"
                  rows={page.items}
                  rowKey={(y) => y.id}
                  columns={[
                    { header: "Academic year", cell: (y) => <span className="text-left"><span className="font-medium text-heading">{y.name}</span><span className="block text-xs text-secondary">{y.year_code}</span>{y.effective_timezone !== INSTITUTION_TIME_ZONE && <span className="block text-xs text-secondary">Time zone on record: {y.effective_timezone}</span>}</span> },
                    { header: "Dates", cell: (y) => `${dayLabel(y.starts_on)} to ${dayLabel(y.ends_on)}` },
                    { header: "Configuration", cell: (y) => configName(y.academic_config_id) },
                    { header: "Status", cell: (y) => <RecordBadge status={y.status} /> },
                    { header: "In effect", cell: (y) => { const e = yearEffect(y); return <Badge tone={e.tone}>{e.label}</Badge>; } },
                    {
                      header: "Actions",
                      align: "right",
                      cell: (y) => (
                        <span className="flex flex-wrap justify-end gap-2">
                          <Button onClick={() => onOpenCalendar(y.id)} aria-label={`Open calendar of ${y.name}`}>Calendar</Button>
                          {canManage && (y.status === "DRAFT" || y.status === "ACTIVE") && (
                            <Button onClick={() => setEditing(y)} aria-label={`Edit ${y.name}`}>Edit</Button>
                          )}
                          {canManage &&
                            actionsFor(y.status).map((action) => (
                              <Button key={action} variant={ACTIONS[action].danger ? "danger" : "secondary"} onClick={() => setTransition({ year: y, action })} aria-label={`${ACTIONS[action].label} ${y.name}`}>
                                {ACTIONS[action].label}
                              </Button>
                            ))}
                        </span>
                      ),
                    },
                  ]}
                />
                <Pagination offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
              </div>
            )
          }
        </ResourceView>
      </Section>

      {editing && (
        <YearDialog
          organizationId={organizationId}
          schoolId={schoolId}
          year={editing === "new" ? null : editing}
          configs={configList}
          onClose={() => setEditing(null)}
          onReload={() => {
            setEditing(null);
            setVersion((v) => v + 1);
          }}
          onSaved={(message) => {
            setEditing(null);
            reload(message);
          }}
        />
      )}
      {transition && (
        <ConfirmDialog
          title={`${ACTIONS[transition.action].label} academic year`}
          confirmLabel={`${ACTIONS[transition.action].label} year`}
          danger={ACTIONS[transition.action].danger}
          action={() => transitionYear(organizationId, schoolId, transition.year.id, transition.action, transition.year.row_version)}
          forbidden="You do not have permission to change academic years."
          onDone={(y) => {
            const done = ACTIONS[transition.action].done;
            setTransition(null);
            reload(`Academic year ${y.name} ${done}.`);
          }}
          onClose={() => setTransition(null)}
          onConflict={() => setVersion((v) => v + 1)}
        >
          <strong>{transition.year.name}</strong>: {ACTIONS[transition.action].text}
        </ConfirmDialog>
      )}
    </div>
  );
}

function YearDialog({
  organizationId,
  schoolId,
  year,
  configs,
  onClose,
  onReload,
  onSaved,
}: {
  organizationId: number;
  schoolId: number;
  year: AcademicYear | null;
  configs: AcademicConfig[];
  onClose: () => void;
  onReload: () => void;
  onSaved: (message: string) => void;
}) {
  const [f, setF] = useState({
    code: year?.year_code ?? "",
    name: year?.name ?? "",
    from: year?.starts_on ?? "",
    to: year?.ends_on ?? "",
    config: year?.academic_config_id ? String(year.academic_config_id) : "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const choices = configs.filter((c) => c.status !== "ARCHIVED" || c.id === year?.academic_config_id);

  async function submit() {
    const p: Record<string, string> = {};
    if (!year && !f.code.trim()) p.code = "Enter a year code.";
    if (!f.name.trim()) p.name = "Enter a name.";
    if (!f.from) p.from = "Enter the first day.";
    if (!f.to) p.to = "Enter the last day.";
    else if (f.from && f.to < f.from) p.to = "The last day cannot be before the first day.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const fields: YearFields = { name: f.name.trim(), starts_on: f.from, ends_on: f.to, academic_config_id: f.config ? Number(f.config) : null };
    if (year) {
      const changes = Object.fromEntries(Object.entries(fields).filter(([k, v]) => v !== year[k as keyof YearFields])) as Partial<YearFields>;
      if (Object.keys(changes).length === 0) {
        onClose();
        return;
      }
      const result = await run(() => updateYear(organizationId, schoolId, year.id, year.row_version, changes));
      if (result?.ok) onSaved(`Academic year ${result.data.name} updated.`);
    } else {
      const result = await run(() => createYear(organizationId, schoolId, { year_code: f.code.trim(), ...fields }));
      if (result?.ok) onSaved(`Draft academic year ${result.data.name} created.`);
    }
  }

  return (
    <FormDialog title={year ? `Edit ${year.name}` : "Add academic year"} submitLabel={year ? "Save changes" : "Create draft year"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden="You do not have permission to change academic years." onReload={onReload} />
      {year?.status === "ACTIVE" && <Notice tone="warning">This year is in effect. The server allows only changes that keep its terms, calendar and configuration consistent.</Notice>}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Year code" error={errors.code} hint={year ? "The code cannot be changed" : "For example 2027-28"}>{(p) => <Input {...p} maxLength={40} disabled={Boolean(year)} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}</FormField>
        <FormField label="Name" error={errors.name}>{(p) => <Input {...p} maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</FormField>
        <FormField label="First day" error={errors.from}>{(p) => <Input {...p} type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />}</FormField>
        <FormField label="Last day" error={errors.to}>{(p) => <Input {...p} type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />}</FormField>
      </div>
      <FormField label="Academic configuration" optional hint="Activation needs an active configuration that covers these dates">
        {(p) => (
          <Select {...p} value={f.config} onChange={(e) => setF({ ...f, config: e.target.value })}>
            <option value="">Choose later</option>
            {choices.map((c) => <option key={c.id} value={c.id}>{c.name} (version {c.version_number}, {c.status.toLowerCase()})</option>)}
          </Select>
        )}
      </FormField>
    </FormDialog>
  );
}
