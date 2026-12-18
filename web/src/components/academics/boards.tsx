"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select } from "@/design-system";
import {
  activateConfig,
  createConfig,
  createConfigFromTemplate,
  listBoards,
  listConfigs,
  listTemplateVersions,
  type AcademicConfig,
  type Board,
  type BoardTemplate,
  type ConfigFields,
} from "@/lib/api/academics";
import { todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { dayLabel, humanize } from "../trusts/legal-common";
import { RecordBadge } from "./common";

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
}

const period = (c: AcademicConfig) =>
  `From ${dayLabel(c.effective_from)}, ${c.effective_to ? `until ${dayLabel(c.effective_to)} (excluded)` : "no end date"}`;

/** The board catalogue and the School's own configurations, each naming the board it follows. */
export function AcademicBoards({ organizationId, schoolId, canManage }: Props) {
  const [version, setVersion] = useState(0);
  const [creating, setCreating] = useState<Board | null>(null);
  const [activating, setActivating] = useState<AcademicConfig | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const boards = useResource(() => listBoards(organizationId, schoolId), `boards-${organizationId}-${schoolId}`);
  const configs = useResource(() => listConfigs(organizationId, schoolId), `configs-${organizationId}-${schoolId}-${version}`);
  const boardName = (id: number | null) => {
    if (id === null) return "No board selected";
    const found = boards.resource.state === "ready" ? boards.resource.data.items.find((b) => b.id === id) : undefined;
    return found?.short_name ?? `Board #${id}`;
  };
  const reload = (message: string) => {
    setNotice(message);
    setVersion((v) => v + 1);
  };

  return (
    <div className="space-y-5">
      <Notice>
        Choosing a board sets which curriculum a configuration follows. It is not a record of affiliation or recognition by
        any board or government body.
      </Notice>
      {!canManage && <Notice>You can view academic setup. Changing it needs the academic management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}

      <Section title="Academic boards">
        <ResourceView resource={boards.resource} onRetry={boards.retry} label="Loading academic boards">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No academic boards">The catalogue has no active boards.</EmptyState>
            ) : (
              <DataTable
                label="Academic boards"
                rows={data.items}
                rowKey={(b) => b.id}
                columns={[
                  { header: "Board", cell: (b) => <span className="text-left"><span className="font-medium text-heading">{b.name}</span><span className="block text-xs text-secondary">{b.short_name}</span>{b.description && <span className="block max-w-md text-xs text-secondary">{b.description}</span>}</span> },
                  { header: "Code", nowrap: true, cell: (b) => b.board_code },
                  { header: "Type", cell: (b) => (b.is_system ? "Product catalogue" : "Additional") },
                  { header: "Status", cell: (b) => <RecordBadge status={b.status} /> },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (b) =>
                      canManage ? (
                        <Button onClick={() => setCreating(b)} aria-label={`Select ${b.short_name} for a new configuration`}>Select board</Button>
                      ) : (
                        <span className="text-xs text-secondary">View only</span>
                      ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>

      <Section
        title="This School’s academic configurations"
        description="A configuration is the School’s own academic setup for a period. An academic year needs an active one. Manage its levels, classes, sections and streams under Configurations."
      >
        <ResourceView resource={configs.resource} onRetry={configs.retry} label="Loading configurations">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No academic configuration yet">Select a board here, or use a template.</EmptyState>
            ) : (
              <DataTable
                label="Academic configurations"
                rows={page.items}
                rowKey={(c) => c.id}
                columns={[
                  { header: "Configuration", cell: (c) => <span className="text-left"><span className="font-medium text-heading">{c.name}</span><span className="block text-xs text-secondary">{c.config_code} · version {c.version_number}</span></span> },
                  { header: "Board", cell: (c) => boardName(c.source_board_id) },
                  { header: "Origin", cell: (c) => (c.source_template_version_id ? "From a template" : "Created directly") },
                  { header: "Effective", cell: period },
                  { header: "Status", cell: (c) => <RecordBadge status={c.status} /> },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (c) =>
                      canManage && c.status === "DRAFT" ? (
                        <Button onClick={() => setActivating(c)} aria-label={`Activate ${c.name}`}>Activate</Button>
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

      {creating && (
        <ConfigDialog
          title={`New configuration for ${creating.short_name}`}
          submitLabel="Create draft configuration"
          board={creating}
          copyFrom={configs.resource.state === "ready" ? configs.resource.data.items : []}
          onClose={() => setCreating(null)}
          save={(fields, extra) => createConfig(organizationId, schoolId, { ...fields, source_board_id: creating.id, source_config_id: extra.sourceConfigId })}
          onSaved={(c) => {
            setCreating(null);
            reload(`Draft configuration ${c.config_code} (version ${c.version_number}) created for ${creating.short_name}.`);
          }}
        />
      )}
      {activating && (
        <ConfirmDialog
          title="Activate configuration"
          confirmLabel="Activate configuration"
          action={() => activateConfig(organizationId, schoolId, activating.id, activating.row_version)}
          forbidden="You do not have permission to activate academic configurations."
          onDone={(c) => {
            setActivating(null);
            reload(`Configuration ${c.config_code} is active.`);
          }}
          onClose={() => setActivating(null)}
          onConflict={() => setVersion((v) => v + 1)}
        >
          Academic years can use <strong>{activating.name}</strong> once it is active. It cannot be returned to draft.
        </ConfirmDialog>
      )}
    </div>
  );
}

/** Creates a configuration; the server validates codes, dates and clashes. */
function ConfigDialog({
  title,
  submitLabel,
  board,
  copyFrom,
  activatable,
  onClose,
  save,
  onSaved,
}: {
  title: string;
  submitLabel: string;
  board: Board;
  copyFrom?: AcademicConfig[];
  activatable?: boolean;
  onClose: () => void;
  save: (fields: ConfigFields, extra: { sourceConfigId: number | null; activate: boolean }) => ReturnType<typeof createConfig>;
  onSaved: (config: AcademicConfig) => void;
}) {
  const [f, setF] = useState({ code: "", name: "", from: todayAtInstitution(), to: "", source: "", activate: false });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.code.trim()) p.code = "Enter a configuration code.";
    if (!f.name.trim()) p.name = "Enter a configuration name.";
    if (!f.from) p.from = "Enter the date it takes effect.";
    if (f.to && f.from && f.to <= f.from) p.to = "The end date must be after the start date.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      save(
        { config_code: f.code.trim(), name: f.name.trim(), effective_from: f.from, effective_to: f.to || null },
        { sourceConfigId: f.source ? Number(f.source) : null, activate: f.activate },
      ),
    );
    if (result?.ok) onSaved(result.data);
  }

  return (
    <FormDialog title={title} submitLabel={submitLabel} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden="You do not have permission to manage academic setup for this School." />
      <p className="text-sm text-secondary">Board: <strong>{board.name}</strong> ({board.board_code})</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Configuration code" error={errors.code} hint="Using an existing code creates its next version">{(p) => <Input {...p} maxLength={40} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}</FormField>
        <FormField label="Configuration name" error={errors.name}>{(p) => <Input {...p} maxLength={160} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</FormField>
        <FormField label="Effective from" error={errors.from}>{(p) => <Input {...p} type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />}</FormField>
        <FormField label="Effective to" optional error={errors.to} hint="The first day it no longer applies">{(p) => <Input {...p} type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />}</FormField>
      </div>
      {copyFrom && copyFrom.length > 0 && (
        <FormField label="Copy structure from" optional>
          {(p) => (
            <Select {...p} value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>
              <option value="">Start empty</option>
              {copyFrom.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.config_code} version {c.version_number})</option>)}
            </Select>
          )}
        </FormField>
      )}
      {activatable && (
        <Checkbox checked={f.activate} onChange={(e) => setF({ ...f, activate: e.target.checked })}>
          Activate the configuration when created
        </Checkbox>
      )}
    </FormDialog>
  );
}

const rowsOf = (value: unknown) => (Array.isArray(value) ? (value as { name?: string }[]) : []);

/** Product-provided templates: read-only here; using one copies it into the School's own configuration. */
export function AcademicTemplates({ organizationId, schoolId, canManage }: Props) {
  const [viewing, setViewing] = useState<BoardTemplate | null>(null);
  const [using, setUsing] = useState<{ board: Board; template: BoardTemplate } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const boards = useResource(() => listBoards(organizationId, schoolId), `tpl-boards-${organizationId}-${schoolId}`);

  return (
    <div className="space-y-5">
      {notice && <Notice tone="success">{notice}</Notice>}
      <Notice>
        Product templates are starting points provided with the product. They are read-only, are not certified board
        specifications, and using one never overwrites an existing configuration.
      </Notice>
      <Section title="Product templates">
        <ResourceView resource={boards.resource} onRetry={boards.retry} label="Loading product templates">
          {(data) => {
            const rows = data.items.flatMap((board) => board.templates.map((template) => ({ board, template })));
            return rows.length === 0 ? (
              <EmptyState title="No product templates">No product template is published.</EmptyState>
            ) : (
              <DataTable
                label="Product academic templates"
                rows={rows}
                rowKey={(r) => r.template.id}
                columns={[
                  { header: "Template", cell: (r) => <span className="text-left"><span className="font-medium text-heading">{r.template.name}</span><span className="block text-xs text-secondary">{r.template.template_code}</span>{r.template.description && <span className="block max-w-md text-xs text-secondary">{r.template.description}</span>}</span> },
                  { header: "Board", cell: (r) => r.board.short_name },
                  { header: "Source", cell: () => <Badge tone="blue">Product</Badge> },
                  { header: "Version", cell: (r) => (r.template.latest_version_number ? `Version ${r.template.latest_version_number}` : "None published") },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (r) => (
                      <span className="flex flex-wrap justify-end gap-2">
                        <Button onClick={() => setViewing(r.template)} aria-label={`View ${r.template.name}`}>View</Button>
                        {canManage && r.template.latest_version_id !== null && (
                          <Button onClick={() => setUsing(r)} aria-label={`Use ${r.template.name}`}>Use template</Button>
                        )}
                      </span>
                    ),
                  },
                ]}
              />
            );
          }}
        </ResourceView>
      </Section>
      {viewing && <TemplatePreview key={viewing.id} organizationId={organizationId} schoolId={schoolId} template={viewing} />}

      <Section title="Trust templates" description="Templates published by your Trust are previewed and adopted on their own screen.">
        <Link className="font-medium text-heading underline underline-offset-2" href={`/trusts/${organizationId}/schools/${schoolId}/trust-templates`}>
          Open Trust templates
        </Link>
      </Section>

      {using && (
        <ConfigDialog
          title={`Use “${using.template.name}”`}
          submitLabel="Create from template"
          board={using.board}
          activatable
          onClose={() => setUsing(null)}
          save={(fields, extra) =>
            createConfigFromTemplate(organizationId, schoolId, { ...fields, template_version_id: using.template.latest_version_id!, activate: extra.activate })
          }
          onSaved={(c) => {
            setUsing(null);
            setNotice(`Configuration ${c.config_code} (version ${c.version_number}, ${humanize(c.status).toLowerCase()}) created from ${using.template.name}. See it under Academic boards.`);
          }}
        />
      )}
    </div>
  );
}

function TemplatePreview({ organizationId, schoolId, template }: { organizationId: number; schoolId: number; template: BoardTemplate }) {
  const versions = useResource(() => listTemplateVersions(organizationId, schoolId, template.id), `tpl-versions-${organizationId}-${schoolId}-${template.id}`);
  return (
    <Section title={`${template.name}: contents`} description="Read-only.">
      <ResourceView resource={versions.resource} onRetry={versions.retry} label="Loading template contents">
        {(data) => {
          const v = data.items.find((x) => x.id === template.latest_version_id) ?? data.items[0];
          if (!v) return <EmptyState title="No published version">This template has nothing to preview.</EmptyState>;
          return (
            <div className="space-y-3">
              <Notice tone="warning">{v.disclaimer}</Notice>
              <dl className="grid gap-3 sm:grid-cols-2">
                {Object.entries(v.structure_json)
                  .filter(([, list]) => rowsOf(list).length > 0)
                  .map(([kind, list]) => (
                    <div key={kind}>
                      <dt className="text-xs font-semibold uppercase tracking-wide text-secondary">{humanize(kind)} ({rowsOf(list).length})</dt>
                      <dd className="text-sm">{rowsOf(list).map((r) => r.name).filter(Boolean).join(", ") || "—"}</dd>
                    </div>
                  ))}
              </dl>
            </div>
          );
        }}
      </ResourceView>
    </Section>
  );
}
