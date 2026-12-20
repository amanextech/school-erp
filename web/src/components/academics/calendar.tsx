"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select } from "@/design-system";
import {
  createEntry,
  createTerm,
  ENTRY_TYPES,
  getYear,
  listEntries,
  listTerms,
  listYears,
  updateEntry,
  updateTerm,
  type AcademicYear,
  type CalendarEntry,
  type EntryFields,
  type EntryType,
  type Term,
  type TermFields,
} from "@/lib/api/academics";
import { useResource } from "@/lib/use-resource";

import { dayLabel, humanize } from "../trusts/legal-common";
import { RecordBadge, yearEffect } from "./common";

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
}

const span = (from: string, to: string) => (from === to ? dayLabel(from) : `${dayLabel(from)} to ${dayLabel(to)}`);
const dayEffect = (value: boolean | null) => (value === null ? "Not stated" : value ? "Working day" : "Non-working day");

export function AcademicCalendar({
  organizationId,
  schoolId,
  canManage,
  yearId,
  onSelectYear,
}: Props & { yearId: number | null; onSelectYear: (id: number) => void }) {
  const years = useResource(() => listYears(organizationId, schoolId, 100, 0), `cal-years-${organizationId}-${schoolId}`);
  return (
    <ResourceView resource={years.resource} onRetry={years.retry} label="Loading academic years">
      {(page) => {
        if (page.items.length === 0) return <EmptyState title="No academic years yet">A calendar belongs to an academic year. Add one first.</EmptyState>;
        // Default to the year in effect today, else the most recent one.
        const chosen = page.items.find((y) => y.id === yearId) ?? page.items.find((y) => yearEffect(y).label === "Current") ?? page.items[0];
        return (
          <div className="space-y-4">
            <FormField label="Academic year">
              {(p) => (
                <Select {...p} value={chosen.id} onChange={(e) => onSelectYear(Number(e.target.value))}>
                  {page.items.map((y) => <option key={y.id} value={y.id}>{y.name} ({y.status.toLowerCase()})</option>)}
                </Select>
              )}
            </FormField>
            <YearCalendar key={chosen.id} organizationId={organizationId} schoolId={schoolId} canManage={canManage} yearId={chosen.id} />
          </div>
        );
      }}
    </ResourceView>
  );
}

function YearCalendar({ organizationId, schoolId, canManage, yearId }: Props & { yearId: number }) {
  const [version, setVersion] = useState(0);
  const [term, setTerm] = useState<Term | "new" | null>(null);
  const [entry, setEntry] = useState<CalendarEntry | "new" | null>(null);
  const [cancelling, setCancelling] = useState<CalendarEntry | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const key = `${organizationId}-${schoolId}-${yearId}-${version}`;
  const year = useResource(() => getYear(organizationId, schoolId, yearId), `cal-year-${key}`);
  const terms = useResource(() => listTerms(organizationId, schoolId, yearId), `cal-terms-${key}`);
  const entries = useResource(() => listEntries(organizationId, schoolId, yearId), `cal-entries-${key}`);
  const termList = terms.resource.state === "ready" ? terms.resource.data.items : [];
  const refresh = () => setVersion((v) => v + 1);
  const done = (message: string) => {
    setTerm(null);
    setEntry(null);
    setCancelling(null);
    setNotice(message);
    refresh();
  };
  const reload = () => {
    setTerm(null);
    setEntry(null);
    refresh();
  };

  return (
    <ResourceView resource={year.resource} onRetry={year.retry} label="Loading calendar">
      {(current) => {
        const effect = yearEffect(current);
        const writable = canManage && (current.status === "DRAFT" || current.status === "ACTIVE");
        return (
          <div className="space-y-4">
            <Notice tone={current.status === "DRAFT" ? "warning" : "info"}>
              <Badge tone={effect.tone}>{effect.label}</Badge> {effect.explanation} Year runs {span(current.starts_on, current.ends_on)}.
            </Notice>
            {notice && <Notice tone="success">{notice}</Notice>}
            <Section title="Terms" actions={writable ? <Button onClick={() => setTerm("new")}>Add term</Button> : undefined}>
              <ResourceView resource={terms.resource} onRetry={terms.retry} label="Loading terms">
                {(data) =>
                  data.items.length === 0 ? (
                    <EmptyState title="No terms">This year has no terms.</EmptyState>
                  ) : (
                    <DataTable
                      label="Terms"
                      rows={data.items}
                      rowKey={(t) => t.id}
                      columns={[
                        { header: "Term", cell: (t) => <span className="text-left"><span className="font-medium text-heading">{t.name}</span><span className="block text-xs text-secondary">{t.term_code}</span></span> },
                        { header: "Dates", cell: (t) => span(t.starts_on, t.ends_on) },
                        { header: "Status", cell: (t) => <RecordBadge status={t.status} /> },
                        {
                          header: "Actions",
                          align: "right",
                          cell: (t) => (writable ? <Button onClick={() => setTerm(t)} aria-label={`Edit term ${t.name}`}>Edit</Button> : <span className="text-xs text-secondary">—</span>),
                        },
                      ]}
                    />
                  )
                }
              </ResourceView>
            </Section>
            <Section
              title="Calendar entries"
              description="Holidays, vacations, events and working-day exceptions. Weekly working days are set under Working patterns, and hours under Shifts."
              actions={writable ? <Button variant="primary" onClick={() => setEntry("new")}>Add calendar entry</Button> : undefined}
            >
              <ResourceView resource={entries.resource} onRetry={entries.retry} label="Loading calendar entries">
                {(data) =>
                  data.items.length === 0 ? (
                    <EmptyState title="No calendar entries">Nothing is recorded for this year.</EmptyState>
                  ) : (
                    <DataTable
                      label="Calendar entries"
                      rows={data.items}
                      rowKey={(e) => e.id}
                      columns={[
                        { header: "Entry", cell: (e) => <span className="text-left"><span className="font-medium text-heading">{e.title}</span>{e.description && <span className="block max-w-sm text-xs text-secondary">{e.description}</span>}</span> },
                        { header: "Type", cell: (e) => humanize(e.entry_type) },
                        { header: "Dates", cell: (e) => span(e.starts_on, e.ends_on) },
                        { header: "Term", cell: (e) => termList.find((t) => t.id === e.academic_term_id)?.name ?? "—" },
                        { header: "Working day", cell: (e) => dayEffect(e.is_working_day) },
                        { header: "Status", cell: (e) => <RecordBadge status={e.status} /> },
                        {
                          header: "Actions",
                          align: "right",
                          cell: (e) =>
                            writable && e.status === "ACTIVE" ? (
                              <span className="flex flex-wrap justify-end gap-2">
                                <Button onClick={() => setEntry(e)} aria-label={`Edit ${e.title}`}>Edit</Button>
                                <Button variant="danger" onClick={() => setCancelling(e)} aria-label={`Cancel entry ${e.title}`}>Cancel entry</Button>
                              </span>
                            ) : (
                              <span className="text-xs text-secondary">—</span>
                            ),
                        },
                      ]}
                    />
                  )
                }
              </ResourceView>
            </Section>

            {term && <TermDialog organizationId={organizationId} schoolId={schoolId} year={current} term={term === "new" ? null : term} onClose={() => setTerm(null)} onReload={reload} onSaved={done} />}
            {entry && <EntryDialog organizationId={organizationId} schoolId={schoolId} year={current} terms={termList} entry={entry === "new" ? null : entry} onClose={() => setEntry(null)} onReload={reload} onSaved={done} />}
            {cancelling && (
              <ConfirmDialog
                title="Cancel calendar entry"
                confirmLabel="Cancel this entry"
                danger
                action={() => updateEntry(organizationId, schoolId, yearId, cancelling.id, cancelling.row_version, { status: "CANCELLED" })}
                forbidden="You do not have permission to change the calendar."
                onDone={() => done(`Entry ${cancelling.title} cancelled. It stays in the record.`)}
                onClose={() => setCancelling(null)}
                onConflict={refresh}
              >
                <strong>{cancelling.title}</strong> ({span(cancelling.starts_on, cancelling.ends_on)}) stops applying. It stays in the record.
              </ConfirmDialog>
            )}
          </div>
        );
      }}
    </ResourceView>
  );
}

interface DialogProps {
  organizationId: number;
  schoolId: number;
  year: AcademicYear;
  onClose: () => void;
  onReload: () => void;
  onSaved: (message: string) => void;
}

/** Only the fields that differ are sent. */
const changed = <T extends object>(next: T, previous: object) =>
  Object.fromEntries(Object.entries(next).filter(([k, v]) => v !== (previous as Record<string, unknown>)[k])) as Partial<T>;

function dateProblems(from: string, to: string, year: AcademicYear) {
  const p: Record<string, string> = {};
  if (!from) p.from = "Enter the first day.";
  else if (from < year.starts_on || from > year.ends_on) p.from = "The date is outside the academic year.";
  if (!to) p.to = "Enter the last day.";
  else if (from && to < from) p.to = "The last day cannot be before the first day.";
  else if (to > year.ends_on) p.to = "The date is outside the academic year.";
  return p;
}

function TermDialog({ organizationId, schoolId, year, term, onClose, onReload, onSaved }: DialogProps & { term: Term | null }) {
  const [f, setF] = useState({ code: term?.term_code ?? "", name: term?.name ?? "", order: String(term?.display_order ?? 1), from: term?.starts_on ?? "", to: term?.ends_on ?? "", status: term?.status ?? "ACTIVE" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p = dateProblems(f.from, f.to, year);
    if (!term && !f.code.trim()) p.code = "Enter a term code.";
    if (!f.name.trim()) p.name = "Enter a name.";
    const order = Number(f.order);
    if (!Number.isInteger(order) || order < 1) p.order = "Enter a whole number from 1.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const fields: TermFields = { name: f.name.trim(), display_order: order, starts_on: f.from, ends_on: f.to };
    const result = term
      ? await run(() => updateTerm(organizationId, schoolId, year.id, term.id, term.row_version, changed({ ...fields, status: f.status }, term)))
      : await run(() => createTerm(organizationId, schoolId, year.id, { term_code: f.code.trim(), ...fields }));
    if (result?.ok) onSaved(`Term ${result.data.name} saved.`);
  }

  return (
    <FormDialog title={term ? `Edit ${term.name}` : "Add term"} submitLabel="Save term" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden="You do not have permission to change the calendar." onReload={onReload} />
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Term code" error={errors.code}>{(p) => <Input {...p} maxLength={40} disabled={Boolean(term)} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}</FormField>
        <FormField label="Term name" error={errors.name}>{(p) => <Input {...p} maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</FormField>
        <FormField label="First day" error={errors.from}>{(p) => <Input {...p} type="date" min={year.starts_on} max={year.ends_on} value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />}</FormField>
        <FormField label="Last day" error={errors.to}>{(p) => <Input {...p} type="date" min={year.starts_on} max={year.ends_on} value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />}</FormField>
        <FormField label="Order" error={errors.order}>{(p) => <Input {...p} type="number" min={1} value={f.order} onChange={(e) => setF({ ...f, order: e.target.value })} />}</FormField>
        {term && (
          <FormField label="Status">
            {(p) => (
              <Select {...p} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as Term["status"] })}>
                <option value="ACTIVE">Active</option>
                <option value="INACTIVE">Inactive</option>
              </Select>
            )}
          </FormField>
        )}
      </div>
    </FormDialog>
  );
}

const DAY_CHOICES = { "": null, yes: true, no: false } as const;

function EntryDialog({ organizationId, schoolId, year, terms, entry, onClose, onReload, onSaved }: DialogProps & { terms: Term[]; entry: CalendarEntry | null }) {
  const [f, setF] = useState({
    title: entry?.title ?? "",
    type: entry?.entry_type ?? ("HOLIDAY" as EntryType),
    from: entry?.starts_on ?? "",
    to: entry?.ends_on ?? "",
    term: "",
    description: entry?.description ?? "",
    day: (entry?.is_working_day == null ? "" : entry.is_working_day ? "yes" : "no") as keyof typeof DAY_CHOICES,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p = dateProblems(f.from, f.to || f.from, year);
    if (!f.title.trim()) p.title = "Enter a title.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const fields: EntryFields = {
      title: f.title.trim(),
      entry_type: f.type,
      starts_on: f.from,
      ends_on: f.to || f.from,
      description: f.description.trim() || null,
      is_working_day: DAY_CHOICES[f.day],
    };
    const result = entry
      ? await run(() => updateEntry(organizationId, schoolId, year.id, entry.id, entry.row_version, changed(fields, entry)))
      : await run(() => createEntry(organizationId, schoolId, year.id, { ...fields, academic_term_id: f.term ? Number(f.term) : null }));
    if (result?.ok) onSaved(`Calendar entry ${result.data.title} saved.`);
  }

  return (
    <FormDialog title={entry ? `Edit ${entry.title}` : "Add calendar entry"} submitLabel="Save entry" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden="You do not have permission to change the calendar." onReload={onReload} />
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Title" error={errors.title}>{(p) => <Input {...p} maxLength={160} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</FormField>
        <FormField label="Entry type">
          {(p) => (
            <Select {...p} value={f.type} onChange={(e) => setF({ ...f, type: e.target.value as EntryType })}>
              {ENTRY_TYPES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
            </Select>
          )}
        </FormField>
        <FormField label="First day" error={errors.from}>{(p) => <Input {...p} type="date" min={year.starts_on} max={year.ends_on} value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />}</FormField>
        <FormField label="Last day" optional error={errors.to} hint="Leave empty for one day">{(p) => <Input {...p} type="date" min={year.starts_on} max={year.ends_on} value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />}</FormField>
        <FormField label="Effect on working day" hint="Holidays and vacations are non-working unless stated otherwise">
          {(p) => (
            <Select {...p} value={f.day} onChange={(e) => setF({ ...f, day: e.target.value as keyof typeof DAY_CHOICES })}>
              <option value="">Not stated</option>
              <option value="yes">Working day</option>
              <option value="no">Non-working day</option>
            </Select>
          )}
        </FormField>
        {!entry && terms.length > 0 && (
          <FormField label="Term" optional>
            {(p) => (
              <Select {...p} value={f.term} onChange={(e) => setF({ ...f, term: e.target.value })}>
                <option value="">No term</option>
                {terms.filter((t) => t.status === "ACTIVE").map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </Select>
            )}
          </FormField>
        )}
      </div>
      <FormField label="Description" optional>{(p) => <Input {...p} maxLength={500} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</FormField>
    </FormDialog>
  );
}
