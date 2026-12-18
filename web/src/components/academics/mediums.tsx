"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select } from "@/design-system";
import type { ConfigDetail } from "@/lib/api/academics";
import {
  createMedium,
  createMediumAssignment,
  effectiveMediums,
  listMediumAssignments,
  listMediums,
  retireMediumAssignment,
  updateMedium,
  type Medium,
  type MediumAssignment,
  type MediumTarget,
} from "@/lib/api/curriculum";
import { useResource } from "@/lib/use-resource";

import { ConfigPicker, ConfigScope, scopeName } from "./config-picker";
import { LifecycleButtons, StatusBadge } from "./master-actions";

const FORBIDDEN = "You do not have permission to manage teaching mediums for this School.";
const TARGETS: Record<MediumTarget, string> = { CONFIG: "Whole configuration", CLASS: "A class", STREAM: "A stream", SECTION: "A section" };
const SOURCES: Record<string, string> = {
  SECTION: "set for the section",
  STREAM: "set for the stream",
  CLASS: "set for the class",
  CONFIG: "set for the whole configuration",
  SCHOOL_DEFAULT: "the School's default medium",
};

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
  configId: number | null;
  onSelectConfig: (configId: number) => void;
}

export function TeachingMediums({ organizationId, schoolId, canManage, configId, onSelectConfig }: Props) {
  const mediums = useResource(() => listMediums(organizationId, schoolId), `mediums-${organizationId}-${schoolId}`);
  const [editing, setEditing] = useState<Medium | "new" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const refresh = () => void mediums.reload();
  const saved = (text: string) => {
    setNotice(text);
    refresh();
  };

  return (
    <div className="space-y-4">
      <Notice>
        A medium of instruction is the language teaching is delivered in. It is separate from a language taught as a subject, and from the language of
        this application. Adding one does not create a subject.
      </Notice>
      {!canManage && <Notice>You can view teaching mediums. Changing them needs the academic management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <Section
        title="Teaching mediums"
        description="The School's list. Any language the School teaches in can be added."
        actions={canManage ? <Button variant="primary" onClick={() => setEditing("new")}>Add teaching medium</Button> : undefined}
      >
        <ResourceView resource={mediums.resource} onRetry={mediums.retry} label="Loading teaching mediums">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No teaching medium">None is recorded for this School.</EmptyState>
            ) : (
              <DataTable
                label="Teaching mediums"
                rows={data.items}
                rowKey={(m) => m.id}
                columns={[
                  {
                    header: "Medium",
                    cell: (m) => (
                      <span>
                        <span className="font-medium text-heading">{m.name}</span>
                        <span className="block text-xs text-secondary">{[m.medium_code, m.description].filter(Boolean).join(" · ")}</span>
                      </span>
                    ),
                  },
                  { header: "Default", cell: (m) => (m.is_default ? <Badge tone="green">School default</Badge> : "No") },
                  { header: "Status", cell: (m) => <StatusBadge status={m.status} /> },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (m) =>
                      canManage ? (
                        <span className="flex flex-wrap justify-end gap-2">
                          <Button onClick={() => setEditing(m)} aria-label={`Edit ${m.name}`}>Edit</Button>
                          <LifecycleButtons
                            record={m}
                            kind="medium"
                            forbidden={FORBIDDEN}
                            action={(status) => updateMedium(organizationId, schoolId, m.id, { expected_row_version: m.row_version, status })}
                            onDone={(row) => saved(`${row.name}: ${row.status.toLowerCase()}.`)}
                            onConflict={refresh}
                          />
                        </span>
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

      <Section title="Medium of instruction" description="Which medium applies within an academic configuration. More than one can be assigned.">
        <ConfigPicker organizationId={organizationId} schoolId={schoolId} configId={configId} onSelectConfig={onSelectConfig}>
          {(chosen) => (
            <ConfigScope organizationId={organizationId} schoolId={schoolId} configId={chosen} canManage={canManage}>
              {(detail, editable, historical) => (
                <Assignments
                  organizationId={organizationId}
                  schoolId={schoolId}
                  detail={detail}
                  editable={editable}
                  historical={historical}
                  mediums={mediums.resource.state === "ready" ? mediums.resource.data.items : []}
                />
              )}
            </ConfigScope>
          )}
        </ConfigPicker>
      </Section>

      {editing && (
        <MediumDialog
          organizationId={organizationId}
          schoolId={schoolId}
          medium={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(m) => {
            setEditing(null);
            saved(`Teaching medium ${m.name} saved.`);
          }}
        />
      )}
    </div>
  );
}

function MediumDialog({
  organizationId,
  schoolId,
  medium,
  onClose,
  onSaved,
}: {
  organizationId: number;
  schoolId: number;
  medium: Medium | null;
  onClose: () => void;
  onSaved: (medium: Medium) => void;
}) {
  const [f, setF] = useState({ code: medium?.medium_code ?? "", name: medium?.name ?? "", description: medium?.description ?? "", isDefault: medium?.is_default ?? false });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!medium && !f.code.trim()) p.code = "Enter a code.";
    if (!f.name.trim()) p.name = "Enter a name.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      medium
        ? updateMedium(organizationId, schoolId, medium.id, {
            expected_row_version: medium.row_version,
            name: f.name.trim(),
            description: f.description.trim(),
            is_default: f.isDefault,
          })
        : createMedium(organizationId, schoolId, {
            medium_code: f.code.trim(),
            name: f.name.trim(),
            description: f.description.trim() || null,
            is_default: f.isDefault,
          }),
    );
    if (result?.ok) onSaved(result.data);
  }

  return (
    <FormDialog title={medium ? `Edit ${medium.name}` : "Add teaching medium"} submitLabel={medium ? "Save changes" : "Add medium"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
      {!medium && (
        <FormField label="Medium code" hint="Letters, digits, hyphen or underscore" error={errors.code}>
          {(p) => <Input {...p} maxLength={40} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}
        </FormField>
      )}
      <FormField label="Medium name" error={errors.name}>{(p) => <Input {...p} maxLength={160} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</FormField>
      <FormField label="Description" optional>{(p) => <Input {...p} maxLength={500} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</FormField>
      {(!medium || medium.status === "ACTIVE") && (
        <Checkbox checked={f.isDefault} onChange={(e) => setF({ ...f, isDefault: e.target.checked })}>School default medium</Checkbox>
      )}
    </FormDialog>
  );
}

function Assignments({
  organizationId,
  schoolId,
  detail,
  editable,
  historical,
  mediums,
}: {
  organizationId: number;
  schoolId: number;
  detail: ConfigDetail;
  editable: boolean;
  historical: boolean;
  mediums: Medium[];
}) {
  const configId = detail.config.id;
  const list = useResource(() => listMediumAssignments(organizationId, schoolId, configId), `medium-assignments-${organizationId}-${schoolId}-${configId}`);
  const [adding, setAdding] = useState(false);
  const [retiring, setRetiring] = useState<MediumAssignment | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const refresh = () => void list.reload();
  // History keeps the name recorded at the time; a configuration still being built shows today's.
  const name = (a: MediumAssignment) =>
    (historical ? a.medium_name_snapshot : mediums.find((m) => m.id === a.medium_id)?.name) ?? a.medium_name_snapshot ?? `Medium #${a.medium_id}`;

  return (
    <div className="space-y-3">
      {notice && <Notice tone="success">{notice}</Notice>}
      {editable && <Button variant="primary" onClick={() => setAdding(true)}>Assign a medium</Button>}
      <ResourceView resource={list.resource} onRetry={list.retry} label="Loading medium assignments">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No medium assigned">Nothing is assigned in this configuration.</EmptyState>
          ) : (
            <DataTable
              label="Medium assignments"
              rows={data.items}
              rowKey={(a) => a.id}
              columns={[
                { header: "Applies to", cell: (a) => scopeName(detail, a) },
                { header: "Medium", cell: name },
                { header: "Preference", cell: (a) => (a.is_primary ? "Primary" : "Additional") },
                { header: "Status", cell: (a) => <Badge tone={a.status === "ACTIVE" ? "green" : "grey"}>{a.status === "ACTIVE" ? "Active" : "Retired"}</Badge> },
                {
                  header: "Actions",
                  align: "right",
                  cell: (a) =>
                    editable && a.status === "ACTIVE" ? (
                      <Button variant="danger" onClick={() => setRetiring(a)} aria-label={`Remove ${name(a)} from ${scopeName(detail, a)}`}>Remove</Button>
                    ) : (
                      <span className="text-xs text-secondary">{editable ? "History" : "Read only"}</span>
                    ),
                },
              ]}
            />
          )
        }
      </ResourceView>
      <Applies organizationId={organizationId} schoolId={schoolId} detail={detail} />
      {adding && (
        <AssignDialog
          organizationId={organizationId}
          schoolId={schoolId}
          detail={detail}
          mediums={mediums.filter((m) => m.status === "ACTIVE")}
          onClose={() => setAdding(false)}
          onSaved={() => {
            setAdding(false);
            setNotice("Medium assigned.");
            refresh();
          }}
        />
      )}
      {retiring && (
        <ConfirmDialog
          title="Remove medium assignment"
          confirmLabel="Remove assignment"
          danger
          action={() => retireMediumAssignment(organizationId, schoolId, configId, retiring.id, retiring.row_version)}
          forbidden={FORBIDDEN}
          onDone={() => {
            setRetiring(null);
            setNotice("Assignment removed. It stays on record as retired.");
            refresh();
          }}
          onClose={() => setRetiring(null)}
          onConflict={refresh}
        >
          {name(retiring)} will no longer apply to {scopeName(detail, retiring)}.
        </ConfirmDialog>
      )}
    </div>
  );
}

function AssignDialog({
  organizationId,
  schoolId,
  detail,
  mediums,
  onClose,
  onSaved,
}: {
  organizationId: number;
  schoolId: number;
  detail: ConfigDetail;
  mediums: Medium[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [f, setF] = useState({ medium: "", target: "CONFIG" as MediumTarget, unit: "", primary: true });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const units =
    f.target === "CLASS"
      ? detail.classes.map((c) => ({ id: c.id, name: c.name }))
      : f.target === "STREAM"
        ? detail.streams.map((s) => ({ id: s.id, name: s.name }))
        : detail.sections.map((s) => ({ id: s.id, name: scopeName(detail, { section_id: s.id }) }));

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.medium) p.medium = "Choose a medium.";
    if (f.target !== "CONFIG" && !f.unit) p.unit = "Choose where it applies.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const unit = (kind: MediumTarget) => (f.target === kind ? Number(f.unit) : null);
    const result = await run(() =>
      createMediumAssignment(organizationId, schoolId, detail.config.id, {
        medium_id: Number(f.medium),
        target_kind: f.target,
        class_id: unit("CLASS"),
        stream_id: unit("STREAM"),
        section_id: unit("SECTION"),
        is_primary: f.primary,
      }),
    );
    if (result?.ok) onSaved();
  }

  return (
    <FormDialog title="Assign a medium" submitLabel="Assign medium" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
      <p className="text-sm text-secondary">Configuration: {detail.config.name}, version {detail.config.version_number}.</p>
      {mediums.length === 0 && <Notice tone="warning">Add an active teaching medium first.</Notice>}
      <FormField label="Medium" error={errors.medium}>
        {(p) => (
          <Select {...p} value={f.medium} onChange={(e) => setF({ ...f, medium: e.target.value })}>
            <option value="">Choose</option>
            {mediums.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </Select>
        )}
      </FormField>
      <FormField label="Applies to">
        {(p) => (
          <Select {...p} value={f.target} onChange={(e) => setF({ ...f, target: e.target.value as MediumTarget, unit: "" })}>
            {Object.entries(TARGETS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        )}
      </FormField>
      {f.target !== "CONFIG" && (
        <FormField label={TARGETS[f.target].replace("A ", "Which ")} error={errors.unit}>
          {(p) => (
            <Select {...p} value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })}>
              <option value="">Choose</option>
              {units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
            </Select>
          )}
        </FormField>
      )}
      <Checkbox checked={f.primary} onChange={(e) => setF({ ...f, primary: e.target.checked })}>Primary medium here</Checkbox>
    </FormDialog>
  );
}

/** The server resolves section, then stream, class, configuration and School default. */
function Applies({ organizationId, schoolId, detail }: { organizationId: number; schoolId: number; detail: ConfigDetail }) {
  const [f, setF] = useState({ cls: "", stream: "" });
  const [asked, setAsked] = useState<typeof f | null>(null);
  if (detail.classes.length === 0) return null;
  return (
    <div className="space-y-2">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (f.cls) setAsked({ ...f });
        }}
      >
        <FormField label="Check a class">
          {(p) => (
            <Select {...p} value={f.cls} onChange={(e) => setF({ ...f, cls: e.target.value })}>
              <option value="">Choose</option>
              {detail.classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          )}
        </FormField>
        {detail.streams.length > 0 && (
          <FormField label="With stream" optional>
            {(p) => (
              <Select {...p} value={f.stream} onChange={(e) => setF({ ...f, stream: e.target.value })}>
                <option value="">None</option>
                {detail.streams.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </Select>
            )}
          </FormField>
        )}
        <Button type="submit" disabled={!f.cls}>Check medium</Button>
      </form>
      {asked && <Answer key={JSON.stringify(asked)} organizationId={organizationId} schoolId={schoolId} configId={detail.config.id} asked={asked} />}
    </div>
  );
}

function Answer({ organizationId, schoolId, configId, asked }: { organizationId: number; schoolId: number; configId: number; asked: { cls: string; stream: string } }) {
  const answer = useResource(
    () => effectiveMediums(organizationId, schoolId, configId, { class_id: Number(asked.cls), stream_id: Number(asked.stream) || undefined }),
    `effective-medium-${organizationId}-${schoolId}-${configId}-${asked.cls}-${asked.stream}`,
  );
  return (
    <ResourceView resource={answer.resource} onRetry={answer.retry} label="Checking medium">
      {(data) =>
        data.mediums.length === 0 ? (
          <Notice>No medium applies to this class.</Notice>
        ) : (
          <Notice>
            Applies: {data.mediums.map((m) => m.name).join(", ")} ({SOURCES[data.source_level] ?? data.source_level}).
          </Notice>
        )
      }
    </ResourceView>
  );
}
