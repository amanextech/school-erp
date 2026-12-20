"use client";

/**
 * Numbering registries (STU-004, STU-018): the admission-number and GR-number formats this school issues from.
 * The two registries are independent counters. Formats are configured through the school's numbering schemes;
 * this screen only shows them and asks the server to preview, create, activate or retire a scheme. It never
 * calculates, reserves or issues a number: the server does, under its own lock.
 */

import Link from "next/link";
import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select, linkClass } from "@/design-system";
import {
  REGISTRY_LABELS,
  RESET_POLICIES,
  activateNumberingScheme,
  createNumberingScheme,
  getRegistries,
  listNumberingSchemes,
  previewNumberingScheme,
  retireNumberingScheme,
  type NumberingScheme,
  type Registry,
  type RegistryStatus,
} from "@/lib/api/student-registers";
import { formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { NotPermitted, useStudentScope } from "./common";

export const NUMBERING_PERM = { view: "numbering.view", manage: "numbering.manage", identifierView: "student_identifier.view" } as const;

const resetLabel = (code: string) => RESET_POLICIES.find(([value]) => value === code)?.[1] ?? code;
const REGISTRIES: Registry[] = ["ADMISSION_NO", "GR_NO"];

export function NumberingRegistries() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const canRegistries = can(NUMBERING_PERM.identifierView);
  const canSchemes = can(NUMBERING_PERM.view);
  const { resource, reload, retry } = useResource(async () => {
    if (!valid || !canRegistries) {
      return { ok: false as const, kind: "forbidden" as const, message: "Your permissions for this school do not include viewing student numbers." };
    }
    return getRegistries(trust.id, schoolId);
  }, `registries-${trust.id}-${schoolId}-${canRegistries}`);

  if (!valid) return <NotPermitted>This address is not valid.</NotPermitted>;
  if (!canRegistries && !canSchemes) return <NotPermitted>Your permissions for this school do not include student numbering.</NotPermitted>;

  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb">
        <Link className={linkClass} href={base}>
          ← Back to students
        </Link>
      </nav>
      <Section
        title="Numbering registries"
        description="Admission numbers and General Register (GR) numbers are separate registries with their own formats and counters. Numbers are issued by the server; this page never assigns one."
      >
        {canRegistries ? (
          <ResourceView resource={resource} onRetry={retry} label="Loading registries">
            {(data) => (
              <div className="grid gap-3 md:grid-cols-2">
                {REGISTRIES.map((registry) => (
                  <RegistryCard key={registry} status={data.items.find((i) => i.registry === registry) ?? null} registry={registry} />
                ))}
              </div>
            )}
          </ResourceView>
        ) : (
          <Notice tone="info">Your permissions do not include the issued-number counts. Number formats are shown below.</Notice>
        )}
      </Section>
      {canSchemes ? (
        REGISTRIES.map((registry) => <SchemeSection key={registry} registry={registry} onChanged={reload} />)
      ) : (
        <Notice tone="info">Your permissions do not include viewing numbering schemes.</Notice>
      )}
    </div>
  );
}

function RegistryCard({ registry, status }: { registry: Registry; status: RegistryStatus | null }) {
  const scheme = status?.scheme ?? null;
  return (
    <div className="rounded-card border border-line bg-surface p-4" data-testid={`registry-${registry}`}>
      <h3 className="text-sm font-semibold text-heading">{REGISTRY_LABELS[registry]}</h3>
      {scheme ? (
        <dl className="mt-2 space-y-1 text-sm">
          <div className="flex gap-2">
            <dt className="text-secondary">Format</dt>
            <dd className="font-mono text-heading">{scheme.format_pattern}</dd>
          </div>
          <div className="flex gap-2">
            <dt className="text-secondary">Scheme</dt>
            <dd>
              {scheme.scheme_code} (version {scheme.version_number})
            </dd>
          </div>
          <div className="flex gap-2">
            <dt className="text-secondary">Restarts</dt>
            <dd>{resetLabel(scheme.reset_policy)}</dd>
          </div>
          <div className="flex gap-2">
            <dt className="text-secondary">Effective</dt>
            <dd>
              {formatDate(scheme.effective_from)}
              {scheme.effective_to ? ` – ${formatDate(scheme.effective_to)}` : " onwards"}
            </dd>
          </div>
        </dl>
      ) : (
        <p className="mt-2 text-sm text-secondary">No active scheme. Numbers cannot be issued automatically until one is activated.</p>
      )}
      <p className="mt-2 text-sm">
        <span className="text-secondary">Numbers issued: </span>
        <span className="font-semibold text-heading">{status ? status.issued_count : "—"}</span>
      </p>
    </div>
  );
}

type Dialog =
  | { kind: "create" }
  | { kind: "preview" | "activate" | "retire"; row: NumberingScheme }
  | null;

function SchemeSection({ registry, onChanged }: { registry: Registry; onChanged: () => Promise<void> }) {
  const { trust, schoolId, can } = useStudentScope();
  const canManage = can(NUMBERING_PERM.manage);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const { resource, reload, retry } = useResource(
    () => listNumberingSchemes(trust.id, schoolId, registry),
    `schemes-${trust.id}-${schoolId}-${registry}`,
  );

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await Promise.all([reload(), onChanged()]);
  }

  return (
    <Section
      title={`${REGISTRY_LABELS[registry]} schemes`}
      description="Each scheme is a version. An issued number is never rewritten when a scheme changes: a new version only affects numbers issued after it takes effect."
      actions={canManage ? <Button onClick={() => setDialog({ kind: "create" })}>{`New ${registry === "GR_NO" ? "GR" : "admission"} scheme`}</Button> : undefined}
    >
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={resource} onRetry={retry} label={`Loading ${REGISTRY_LABELS[registry]} schemes`}>
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No schemes yet">
              {canManage ? "Create a scheme, then activate it, to start issuing numbers." : "No scheme has been configured for this registry."}
            </EmptyState>
          ) : (
            <DataTable
              label={`${REGISTRY_LABELS[registry]} schemes`}
              rows={data.items}
              rowKey={(s) => s.id}
              columns={[
                { header: "Scheme", cell: (s) => `${s.scheme_code} (v${s.version_number})` },
                { header: "Format", cell: (s) => <span className="font-mono">{s.format_pattern}</span> },
                { header: "Restarts", cell: (s) => resetLabel(s.reset_policy) },
                {
                  header: "Effective",
                  nowrap: true,
                  cell: (s) => `${formatDate(s.effective_from)}${s.effective_to ? ` – ${formatDate(s.effective_to)}` : " onwards"}`,
                },
                { header: "Status", cell: (s) => <Badge tone={s.status === "ACTIVE" ? "green" : s.status === "DRAFT" ? "amber" : "grey"}>{s.status === "ACTIVE" ? "Active" : s.status === "DRAFT" ? "Draft" : "Retired"}</Badge> },
                {
                  header: "Actions",
                  cell: (s) => (
                    <span className="flex flex-wrap gap-2">
                      <Button onClick={() => setDialog({ kind: "preview", row: s })}>Preview</Button>
                      {canManage && s.status === "DRAFT" && <Button onClick={() => setDialog({ kind: "activate", row: s })}>Activate</Button>}
                      {canManage && s.status !== "RETIRED" && <Button onClick={() => setDialog({ kind: "retire", row: s })}>Retire</Button>}
                    </span>
                  ),
                },
              ]}
            />
          )
        }
      </ResourceView>

      {dialog?.kind === "create" && (
        <CreateScheme registry={registry} onClose={() => setDialog(null)} onDone={() => void done("Scheme created as a draft. Activate it to start using it.")} />
      )}
      {dialog?.kind === "preview" && <PreviewScheme row={dialog.row} onClose={() => setDialog(null)} />}
      {dialog?.kind === "activate" && (
        <ConfirmDialog
          title={`Activate ${dialog.row.scheme_code} v${dialog.row.version_number}`}
          confirmLabel="Activate scheme"
          action={() => activateNumberingScheme(trust.id, schoolId, dialog.row.id, dialog.row.row_version)}
          forbidden="Your permissions do not allow activating numbering schemes."
          onDone={() => void done("Scheme activated.")}
          onClose={() => setDialog(null)}
          onConflict={() => void reload()}
        >
          <p className="text-sm text-secondary">
            New numbers will follow this format from its effective date. Numbers already issued are not changed. The server refuses a scheme that would
            overlap another active one.
          </p>
        </ConfirmDialog>
      )}
      {dialog?.kind === "retire" && (
        <RetireScheme row={dialog.row} onClose={() => setDialog(null)} onDone={() => void done("Scheme end date recorded.")} onStale={() => void reload()} />
      )}
    </Section>
  );
}

const TOKENS = "{PREFIX} {SUFFIX} {SEQ} {YYYY} {YY} {AY} {SCHOOL_CODE}";

function CreateScheme({ registry, onClose, onDone }: { registry: Registry; onClose: () => void; onDone: () => void }) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const today = todayAtInstitution();
  const [form, setForm] = useState({
    scheme_code: "",
    prefix: "",
    suffix: "",
    padding_width: "4",
    start_number: "1",
    format_pattern: "{PREFIX}{SEQ}",
    reset_policy: "NEVER",
    effective_from: today,
    effective_to: "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const set = (patch: Partial<typeof form>) => setForm({ ...form, ...patch });

  async function submit() {
    const next: Record<string, string> = {};
    if (!form.scheme_code.trim()) next.scheme_code = "Enter a scheme code.";
    if ((form.format_pattern.match(/\{SEQ\}/g) ?? []).length !== 1) next.format_pattern = "The format must contain {SEQ} exactly once.";
    const width = Number(form.padding_width);
    if (!Number.isInteger(width) || width < 1 || width > 12) next.padding_width = "Enter a whole number from 1 to 12.";
    const start = Number(form.start_number);
    if (!Number.isInteger(start) || start < 1) next.start_number = "Enter a whole number of 1 or more.";
    if (!form.effective_from) next.effective_from = "Choose the first day the scheme applies.";
    if (form.effective_to && form.effective_from && form.effective_to < form.effective_from) next.effective_to = "The end date cannot be before the start date.";
    setErrors(next);
    if (Object.keys(next).length) return;
    const result = await action.run(() =>
      createNumberingScheme(trust.id, schoolId, {
        scheme_code: form.scheme_code.trim(),
        reference_type: registry,
        prefix: form.prefix,
        suffix: form.suffix,
        padding_width: width,
        start_number: start,
        format_pattern: form.format_pattern.trim(),
        reset_policy: form.reset_policy,
        effective_from: form.effective_from,
        effective_to: form.effective_to || null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`New ${REGISTRY_LABELS[registry]} scheme`} submitLabel="Create scheme" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Scheme code" error={errors.scheme_code}>
        {(props) => <Input {...props} value={form.scheme_code} maxLength={40} onChange={(e) => set({ scheme_code: e.target.value })} />}
      </FormField>
      <FormField label="Format" error={errors.format_pattern} hint={`Placeholders: ${TOKENS}. {SEQ} is required once. Keep digits from the other placeholders apart from {SEQ}.`}>
        {(props) => <Input {...props} value={form.format_pattern} maxLength={120} onChange={(e) => set({ format_pattern: e.target.value })} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Prefix" optional>
          {(props) => <Input {...props} value={form.prefix} maxLength={32} onChange={(e) => set({ prefix: e.target.value })} />}
        </FormField>
        <FormField label="Suffix" optional>
          {(props) => <Input {...props} value={form.suffix} maxLength={32} onChange={(e) => set({ suffix: e.target.value })} />}
        </FormField>
        <FormField label="Digits (zero padding)" error={errors.padding_width}>
          {(props) => <Input {...props} inputMode="numeric" value={form.padding_width} onChange={(e) => set({ padding_width: e.target.value })} />}
        </FormField>
        <FormField label="First number" error={errors.start_number}>
          {(props) => <Input {...props} inputMode="numeric" value={form.start_number} onChange={(e) => set({ start_number: e.target.value })} />}
        </FormField>
      </div>
      <FormField label="Restart the sequence">
        {(props) => (
          <Select {...props} value={form.reset_policy} onChange={(e) => set({ reset_policy: e.target.value })}>
            {RESET_POLICIES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Effective from" error={errors.effective_from}>
          {(props) => <Input {...props} type="date" value={form.effective_from} onChange={(e) => set({ effective_from: e.target.value })} />}
        </FormField>
        <FormField label="Effective to" optional error={errors.effective_to}>
          {(props) => <Input {...props} type="date" value={form.effective_to} onChange={(e) => set({ effective_to: e.target.value })} />}
        </FormField>
      </div>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow configuring numbering schemes." />
    </FormDialog>
  );
}

function PreviewScheme({ row, onClose }: { row: NumberingScheme; onClose: () => void }) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [asOf, setAsOf] = useState(todayAtInstitution());
  const [shown, setShown] = useState<string | null>(null);

  async function submit() {
    setShown(null);
    const result = await action.run(() => previewNumberingScheme(trust.id, schoolId, row.id, asOf));
    if (result?.ok) setShown(result.data.preview_value);
  }

  return (
    <FormDialog title={`Preview ${row.scheme_code} v${row.version_number}`} submitLabel="Show preview" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">A preview shows what the next number would look like. It does not use or reserve a number.</p>
      <FormField label="As of">
        {(props) => <Input {...props} type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />}
      </FormField>
      {shown && (
        <p className="text-sm" role="status">
          Next number would be <Badge tone="blue">{shown}</Badge>
        </p>
      )}
      <ActionError failure={action.failure} forbidden="Your permissions do not allow previewing numbering schemes." />
    </FormDialog>
  );
}

function RetireScheme({ row, onClose, onDone, onStale }: { row: NumberingScheme; onClose: () => void; onDone: () => void; onStale: () => void }) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const today = todayAtInstitution();
  const [endOn, setEndOn] = useState(today);
  const [error, setError] = useState<string | undefined>();

  async function submit() {
    if (!endOn || endOn < today) {
      setError("Choose today or a later date. Past applicability is preserved.");
      return;
    }
    setError(undefined);
    const result = await action.run(() => retireNumberingScheme(trust.id, schoolId, row.id, row.row_version, endOn));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Retire ${row.scheme_code} v${row.version_number}`} submitLabel="Retire scheme" danger pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The scheme stops issuing numbers after the date you choose. Issued numbers keep their values. A scheme that has already issued numbers can only be
        ended from a later date; the server refuses anything else. Activate a replacement to keep issuing numbers.
      </p>
      <FormField label="Last day the scheme applies" error={error}>
        {(props) => <Input {...props} type="date" min={today} value={endOn} onChange={(e) => setEndOn(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow retiring numbering schemes." onReload={onStale} />
    </FormDialog>
  );
}
