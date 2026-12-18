"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select, type BadgeTone } from "@/design-system";
import {
  activateProgressionRule,
  createProgressionRule,
  getConfig,
  listProgressionRules,
  previewProgression,
  retireProgressionRule,
  type ConfigDetail,
  type ProgressionOutcome,
  type ProgressionRule,
} from "@/lib/api/academics";
import { todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { dayLabel } from "../trusts/legal-common";
import { ConfigPicker } from "./config-picker";

const OUTCOMES: Record<ProgressionOutcome, string> = {
  PROMOTE: "Promote to another class",
  GRADUATE: "Graduate (no next class)",
  RETAIN: "Stay in the same class",
  ALTERNATIVE_PATHWAY: "Alternative pathway",
};
const STATUS: Record<ProgressionRule["status"], [BadgeTone, string]> = {
  DRAFT: ["amber", "Draft"],
  ACTIVE: ["green", "Active"],
  RETIRED: ["grey", "Retired"],
  CANCELLED: ["grey", "Cancelled"],
};
const FORBIDDEN = "You do not have permission to manage progression rules for this School.";

const period = (r: ProgressionRule) => `From ${dayLabel(r.effective_from)}${r.effective_to ? `, until ${dayLabel(r.effective_to)} (excluded)` : ""}`;

/** Class and stream names of one configuration, as "Class 11 (Science)". */
function namer(detail: ConfigDetail) {
  return (classId: number | null, streamId: number | null) => {
    if (classId === null) return "No next class";
    const cls = detail.classes.find((c) => c.id === classId);
    const stream = streamId === null ? null : detail.streams.find((s) => s.id === streamId);
    const name = cls ? `${cls.name}${cls.status === "ACTIVE" ? "" : " (inactive)"}` : `Class #${classId}`;
    return streamId === null ? name : `${name} (${stream?.name ?? `Stream #${streamId}`})`;
  };
}

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
  configId: number | null;
  onSelectConfig: (configId: number) => void;
  onOpenStructure: () => void;
}

export function AcademicProgression({ organizationId, schoolId, canManage, configId, onSelectConfig, onOpenStructure }: Props) {
  return (
    <div className="space-y-4">
      <Notice>
        Progression rules describe which class follows which. They do not promote, enrol or hold back any student.
      </Notice>
      {!canManage && <Notice>You can view progression rules. Changing them needs the academic progression permission.</Notice>}
      <ConfigPicker organizationId={organizationId} schoolId={schoolId} configId={configId} onSelectConfig={onSelectConfig} onOpenStructure={onOpenStructure}>
        {(chosen) => <Rules organizationId={organizationId} schoolId={schoolId} canManage={canManage} configId={chosen} />}
      </ConfigPicker>
    </div>
  );
}

function Rules({ organizationId, schoolId, canManage, configId }: { organizationId: number; schoolId: number; canManage: boolean; configId: number }) {
  const detail = useResource(() => getConfig(organizationId, schoolId, configId), `progression-detail-${organizationId}-${schoolId}-${configId}`);
  const rules = useResource(() => listProgressionRules(organizationId, schoolId, configId), `progression-rules-${organizationId}-${schoolId}-${configId}`);
  const [adding, setAdding] = useState(false);
  const [change, setChange] = useState<{ rule: ProgressionRule; action: "activate" | "retire" } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // In place, so that an open dialog keeps the server's refusal on screen.
  const refresh = () => void rules.reload();
  const today = todayAtInstitution();
  /** Mirrors what the server will do, to name the action honestly. */
  const cancels = (r: ProgressionRule) => r.status === "DRAFT" || r.effective_from >= today;

  return (
    <ResourceView resource={detail.resource} onRetry={detail.retry} label="Loading classes">
      {(data) => {
        const name = namer(data);
        const archived = data.config.status === "ARCHIVED";
        const editable = canManage && !archived;
        const hasClasses = data.classes.some((c) => c.status === "ACTIVE");
        return (
          <div className="space-y-4">
            {notice && <Notice tone="success">{notice}</Notice>}
            {archived && <Notice tone="warning">This configuration is archived. Its rules are kept as history; none can be added or activated.</Notice>}
            {editable && !hasClasses && <Notice tone="warning">Add classes to this configuration before writing rules.</Notice>}
            <Section
              title="Progression rules"
              description="A rule cannot be edited. To change one, retire or cancel it and add another."
              actions={editable && hasClasses ? <Button variant="primary" onClick={() => setAdding(true)}>Add progression rule</Button> : undefined}
            >
              <ResourceView resource={rules.resource} onRetry={rules.retry} label="Loading progression rules">
                {(list) =>
                  list.items.length === 0 ? (
                    <EmptyState title="No progression rules">No rule is recorded for this configuration.</EmptyState>
                  ) : (
                    <DataTable
                      label="Progression rules"
                      rows={list.items}
                      rowKey={(r) => r.id}
                      columns={[
                        {
                          header: "Progression",
                          cell: (r) => (
                            <span className="text-left">
                              <span className="font-medium text-heading">
                                {name(r.source_class_id, r.source_stream_id)} → {name(r.target_class_id, r.target_stream_id)}
                              </span>
                              <span className="block text-xs text-secondary">{r.rule_name}</span>
                            </span>
                          ),
                        },
                        {
                          header: "Outcome",
                          cell: (r) => (
                            <span>
                              {OUTCOMES[r.outcome_type]}
                              <span className="block text-xs text-secondary">
                                {[r.is_default ? "Default" : "Additional", r.requires_approval ? "marked as needing approval" : "", r.criteria_json ? "has recorded criteria" : ""]
                                  .filter(Boolean)
                                  .join(", ")}
                              </span>
                            </span>
                          ),
                        },
                        { header: "Effective", cell: period },
                        { header: "Status", cell: (r) => <Badge tone={STATUS[r.status][0]}>{STATUS[r.status][1]}</Badge> },
                        {
                          header: "Actions",
                          align: "right",
                          cell: (r) => {
                            const open = canManage && (r.status === "DRAFT" || r.status === "ACTIVE");
                            if (!open) return <span className="text-xs text-secondary">{canManage ? "History" : "View only"}</span>;
                            return (
                              <span className="flex flex-wrap justify-end gap-2">
                                {r.status === "DRAFT" && !archived && (
                                  <Button onClick={() => setChange({ rule: r, action: "activate" })} aria-label={`Activate rule ${r.rule_name}`}>Activate</Button>
                                )}
                                <Button variant="danger" onClick={() => setChange({ rule: r, action: "retire" })} aria-label={`${cancels(r) ? "Cancel" : "Retire"} rule ${r.rule_name}`}>
                                  {cancels(r) ? "Cancel rule" : "Retire"}
                                </Button>
                              </span>
                            );
                          },
                        },
                      ]}
                    />
                  )
                }
              </ResourceView>
            </Section>

            <Applies organizationId={organizationId} schoolId={schoolId} detail={data} />

            {adding && (
              <RuleDialog
                organizationId={organizationId}
                schoolId={schoolId}
                detail={data}
                onClose={() => setAdding(false)}
                onSaved={(rule) => {
                  setAdding(false);
                  setNotice(`Draft rule ${rule.rule_name} added. It applies only after activation.`);
                  refresh();
                }}
              />
            )}
            {change && (
              <ConfirmDialog
                title={change.action === "activate" ? "Activate progression rule" : cancels(change.rule) ? "Cancel progression rule" : "Retire progression rule"}
                confirmLabel={change.action === "activate" ? "Activate rule" : cancels(change.rule) ? "Cancel this rule" : "Retire rule"}
                danger={change.action === "retire"}
                action={() =>
                  (change.action === "activate" ? activateProgressionRule : retireProgressionRule)(organizationId, schoolId, change.rule.id, change.rule.row_version)
                }
                forbidden={FORBIDDEN}
                onDone={(rule) => {
                  setChange(null);
                  setNotice(`Rule ${rule.rule_name}: ${STATUS[rule.status][1].toLowerCase()}.`);
                  refresh();
                }}
                onClose={() => setChange(null)}
                onConflict={refresh}
              >
                <strong>{change.rule.rule_name}</strong>:{" "}
                {change.action === "activate"
                  ? "It applies from its start date. It cannot be edited or returned to draft. No student is moved."
                  : cancels(change.rule)
                    ? "It has not applied to any past day, so it is cancelled and kept on record."
                    : "It stops applying from today. The period it covered is kept as history."}
              </ConfirmDialog>
            )}
          </div>
        );
      }}
    </ResourceView>
  );
}

function RuleDialog({
  organizationId,
  schoolId,
  detail,
  onClose,
  onSaved,
}: {
  organizationId: number;
  schoolId: number;
  detail: ConfigDetail;
  onClose: () => void;
  onSaved: (rule: ProgressionRule) => void;
}) {
  const [f, setF] = useState({
    name: "",
    source: "",
    sourceStream: "",
    outcome: "PROMOTE" as ProgressionOutcome,
    target: "",
    targetStream: "",
    isDefault: true,
    approval: false,
    from: todayAtInstitution(),
    to: "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const classes = detail.classes.filter((c) => c.status === "ACTIVE");
  const streams = detail.streams.filter((s) => s.status === "ACTIVE");
  const graduates = f.outcome === "GRADUATE";
  const retains = f.outcome === "RETAIN";
  // The server refuses a stream on a class that does not allow streams.
  const allowsStreams = (id: string) => classes.some((c) => String(c.id) === id && c.allows_streams);
  const destination = retains ? f.source : f.target;

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.name.trim()) p.name = "Enter a rule name.";
    if (!f.source) p.source = "Choose the class.";
    if (!graduates && !retains && !f.target) p.target = "Choose the next class.";
    if (!f.from) p.from = "Enter the date it applies from.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const source = Number(f.source);
    const result = await run(() =>
      createProgressionRule(organizationId, schoolId, {
        config_id: detail.config.id,
        rule_name: f.name.trim(),
        source_class_id: source,
        source_stream_id: f.sourceStream ? Number(f.sourceStream) : null,
        outcome_type: f.outcome,
        target_class_id: graduates ? null : retains ? source : Number(f.target),
        target_stream_id: graduates || !f.targetStream ? null : Number(f.targetStream),
        is_default: f.isDefault,
        requires_approval: f.approval,
        effective_from: f.from,
        effective_to: f.to || null,
      }),
    );
    if (result?.ok) onSaved(result.data);
  }

  const classSelect = (label: string, key: "source" | "target", rows: ConfigDetail["classes"]) => (
    <FormField label={label} error={errors[key]}>
      {(p) => (
        <Select {...p} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value, [`${key}Stream`]: "" })}>
          <option value="">Choose</option>
          {rows.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
      )}
    </FormField>
  );
  const streamSelect = (label: string, key: "sourceStream" | "targetStream", none: string) => (
    <FormField label={label} optional>
      {(p) => (
        <Select {...p} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })}>
          <option value="">{none}</option>
          {streams.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>
      )}
    </FormField>
  );

  return (
    <FormDialog title="Add progression rule" submitLabel="Create draft rule" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
      <p className="text-sm text-secondary">
        Configuration: {detail.config.name}, version {detail.config.version_number}. Both classes belong to it.
        {detail.config.is_locked_for_history ? " It is in use, so a rule cannot start before today." : ""}
      </p>
      <FormField label="Rule name" error={errors.name}>{(p) => <Input {...p} maxLength={160} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        {classSelect("From class", "source", classes)}
        {streams.length > 0 && allowsStreams(f.source) && streamSelect("From stream", "sourceStream", "Any stream")}
        <FormField label="Outcome">
          {(p) => (
            <Select {...p} value={f.outcome} onChange={(e) => setF({ ...f, outcome: e.target.value as ProgressionOutcome, target: "", targetStream: "" })}>
              {Object.entries(OUTCOMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          )}
        </FormField>
        {!graduates && !retains && classSelect("To class", "target", f.outcome === "PROMOTE" ? classes.filter((c) => String(c.id) !== f.source) : classes)}
        {!graduates && streams.length > 0 && allowsStreams(destination) && streamSelect("To stream", "targetStream", "Not specified")}
        <FormField label="Effective from" error={errors.from}>{(p) => <Input {...p} type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />}</FormField>
        <FormField label="Effective to" optional hint="The first day it no longer applies">{(p) => <Input {...p} type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />}</FormField>
      </div>
      <Checkbox checked={f.isDefault} onChange={(e) => setF({ ...f, isDefault: e.target.checked })}>Default rule for this class and stream</Checkbox>
      <Checkbox checked={f.approval} onChange={(e) => setF({ ...f, approval: e.target.checked })}>Mark as needing approval when students are promoted</Checkbox>
    </FormDialog>
  );
}

/** Asks the server which rules apply to a class on a date. Read-only. */
function Applies({ organizationId, schoolId, detail }: { organizationId: number; schoolId: number; detail: ConfigDetail }) {
  const [f, setF] = useState({ source: "", stream: "", on: todayAtInstitution() });
  const [asked, setAsked] = useState<typeof f | null>(null);
  if (detail.classes.length === 0) return null;
  return (
    <Section title="Which rule applies?" description="Read-only check of the rules in effect for a class on a date.">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (f.source && f.on) setAsked({ ...f });
        }}
      >
        <FormField label="Class">
          {(p) => (
            <Select {...p} value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>
              <option value="">Choose</option>
              {detail.classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          )}
        </FormField>
        {detail.streams.length > 0 && (
          <FormField label="Stream" optional>
            {(p) => (
              <Select {...p} value={f.stream} onChange={(e) => setF({ ...f, stream: e.target.value })}>
                <option value="">None</option>
                {detail.streams.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </Select>
            )}
          </FormField>
        )}
        <FormField label="On date">{(p) => <Input {...p} type="date" value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} />}</FormField>
        <Button type="submit" disabled={!f.source || !f.on}>Check</Button>
      </form>
      {asked && <Answer key={JSON.stringify(asked)} organizationId={organizationId} schoolId={schoolId} detail={detail} asked={asked} />}
    </Section>
  );
}

function Answer({
  organizationId,
  schoolId,
  detail,
  asked,
}: {
  organizationId: number;
  schoolId: number;
  detail: ConfigDetail;
  asked: { source: string; stream: string; on: string };
}) {
  const answer = useResource(
    () =>
      previewProgression(organizationId, schoolId, {
        config_id: detail.config.id,
        source_class_id: Number(asked.source),
        source_stream_id: asked.stream ? Number(asked.stream) : null,
        as_of: asked.on,
      }),
    `progression-preview-${organizationId}-${schoolId}-${detail.config.id}-${asked.source}-${asked.stream}-${asked.on}`,
  );
  const name = namer(detail);
  return (
    <ResourceView resource={answer.resource} onRetry={answer.retry} label="Checking rules">
      {(data) =>
        data.available_pathways.length === 0 ? (
          <Notice>No rule applies on {dayLabel(asked.on)}.</Notice>
        ) : (
          <div className="text-sm">
            <p className="font-medium text-heading">On {dayLabel(asked.on)}, in the server&rsquo;s order of preference:</p>
            <ol className="list-decimal pl-5">
              {data.available_pathways.map((r) => (
                <li key={r.id}>
                  {name(r.source_class_id, r.source_stream_id)} → {name(r.target_class_id, r.target_stream_id)}: {r.rule_name}
                  {r.id === data.default_rule?.id ? " (applies first)" : ""}
                </li>
              ))}
            </ol>
          </div>
        )
      }
    </ResourceView>
  );
}
