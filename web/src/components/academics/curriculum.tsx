"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select } from "@/design-system";
import type { ConfigDetail } from "@/lib/api/academics";
import {
  addGroupItem,
  createGroup,
  createOffering,
  listGroups,
  listOfferings,
  listSubjects,
  retireGroup,
  retireGroupItem,
  retireOffering,
  updateGroup,
  updateOffering,
  type GroupKind,
  type GroupMember,
  type Offering,
  type OfferingType,
  type Subject,
  type SubjectGroup,
} from "@/lib/api/curriculum";
import { useResource } from "@/lib/use-resource";

import { ConfigPicker, ConfigScope, scopeName } from "./config-picker";

const TYPES: Record<OfferingType, string> = { MANDATORY: "Compulsory", ELECTIVE: "Elective" };
const KINDS: Record<GroupKind, string> = { MANDATORY_SET: "Compulsory set", ELECTIVE_GROUP: "Elective group" };
const FORBIDDEN = "You do not have permission to manage the curriculum for this School.";
const state = (status: string) => <Badge tone={status === "ACTIVE" ? "green" : "grey"}>{status === "ACTIVE" ? "Active" : "Retired"}</Badge>;
const whole = (value: string) => (value === "" ? null : Number(value));

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
  configId: number | null;
  onSelectConfig: (configId: number) => void;
  onOpenStructure: () => void;
}

export function Curriculum({ organizationId, schoolId, canManage, configId, onSelectConfig, onOpenStructure }: Props) {
  return (
    <div className="space-y-4">
      <Notice>
        The curriculum records what a configuration teaches. It does not enrol any student in a subject or decide examination eligibility.
      </Notice>
      {!canManage && <Notice>You can view the curriculum. Changing it needs the academic management permission.</Notice>}
      <ConfigPicker organizationId={organizationId} schoolId={schoolId} configId={configId} onSelectConfig={onSelectConfig} onOpenStructure={onOpenStructure}>
        {(chosen) => (
          <ConfigScope organizationId={organizationId} schoolId={schoolId} configId={chosen} canManage={canManage}>
            {(detail, editable) => <Contents organizationId={organizationId} schoolId={schoolId} detail={detail} editable={editable} />}
          </ConfigScope>
        )}
      </ConfigPicker>
    </div>
  );
}

type Dialog =
  | { kind: "offering"; row: Offering | null }
  | { kind: "retire-offering"; row: Offering }
  | { kind: "group"; row: SubjectGroup | null }
  | { kind: "retire-group"; row: SubjectGroup }
  | { kind: "member"; row: SubjectGroup }
  | { kind: "remove-member"; row: SubjectGroup; member: GroupMember; name: string };

function Contents({ organizationId, schoolId, detail, editable }: { organizationId: number; schoolId: number; detail: ConfigDetail; editable: boolean }) {
  const configId = detail.config.id;
  const key = `${organizationId}-${schoolId}-${configId}`;
  const offerings = useResource(() => listOfferings(organizationId, schoolId, configId), `offerings-${key}`);
  const groups = useResource(() => listGroups(organizationId, schoolId, configId), `groups-${key}`);
  const subjects = useResource(() => listSubjects(organizationId, schoolId), `curriculum-subjects-${key}`);
  const [open, setOpen] = useState<Dialog | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const rows = offerings.resource.state === "ready" ? offerings.resource.data.items : [];
  const refresh = () => {
    void offerings.reload();
    void groups.reload();
  };
  const done = (text: string) => {
    setOpen(null);
    setNotice(text);
    refresh();
  };
  const dialogProps = { organizationId, schoolId, detail, onClose: () => setOpen(null), onSaved: done };
  const subject = (o: Offering) => `${o.subject_name_snapshot} (${o.subject_code_snapshot})`;

  return (
    <div className="space-y-4">
      {notice && <Notice tone="success">{notice}</Notice>}
      <Section
        title="Curriculum offerings"
        description="Subjects taught in this configuration, with the code and name recorded when added."
        actions={editable ? <Button variant="primary" onClick={() => setOpen({ kind: "offering", row: null })}>Add offering</Button> : undefined}
      >
        <ResourceView resource={offerings.resource} onRetry={offerings.retry} label="Loading offerings">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No offering">No subject is offered in this configuration yet.</EmptyState>
            ) : (
              <DataTable
                label="Curriculum offerings"
                rows={data.items}
                rowKey={(o) => o.id}
                columns={[
                  { header: "Subject", cell: (o) => <span className="font-medium text-heading">{subject(o)}</span> },
                  { header: "Applies to", cell: (o) => scopeName(detail, o) },
                  { header: "Type", cell: (o) => TYPES[o.offering_type] },
                  { header: "Order", cell: (o) => o.display_order },
                  { header: "Status", cell: (o) => state(o.status) },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (o) =>
                      editable && o.status === "ACTIVE" ? (
                        <span className="flex flex-wrap justify-end gap-2">
                          <Button onClick={() => setOpen({ kind: "offering", row: o })} aria-label={`Edit offering ${subject(o)} for ${scopeName(detail, o)}`}>Edit</Button>
                          <Button variant="danger" onClick={() => setOpen({ kind: "retire-offering", row: o })} aria-label={`Retire offering ${subject(o)} for ${scopeName(detail, o)}`}>Retire</Button>
                        </span>
                      ) : (
                        <span className="text-xs text-secondary">{editable ? "History" : "Read only"}</span>
                      ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>

      <Section
        title="Subject groups"
        description="Sets of offerings taken together or chosen from. Retiring an offering removes it from its groups."
        actions={editable ? <Button variant="primary" onClick={() => setOpen({ kind: "group", row: null })}>Add subject group</Button> : undefined}
      >
        <ResourceView resource={groups.resource} onRetry={groups.retry} label="Loading subject groups">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No subject group">None is recorded in this configuration.</EmptyState>
            ) : (
              <DataTable
                label="Subject groups"
                rows={data.items}
                rowKey={(g) => g.id}
                columns={[
                  {
                    header: "Group",
                    cell: (g) => (
                      <span>
                        <span className="font-medium text-heading">{g.name}</span>
                        <span className="block text-xs text-secondary">{g.group_code}</span>
                      </span>
                    ),
                  },
                  { header: "Kind", cell: (g) => KINDS[g.group_kind] },
                  { header: "Applies to", cell: (g) => scopeName(detail, g) },
                  { header: "Selection", cell: (g) => `At least ${g.min_select}, at most ${g.max_select}` },
                  {
                    header: "Members",
                    cell: (g) =>
                      g.items.length === 0 ? (
                        <span className="text-secondary">No subjects yet</span>
                      ) : (
                        <ul aria-label={`Members of ${g.name}`} className="space-y-2">
                          {g.items.map((item) => {
                            const offering = rows.find((o) => o.id === item.offering_id);
                            const name = offering ? subject(offering) : "Subject not available";
                            return (
                              <li key={item.id} className="flex flex-wrap items-center justify-between gap-2">
                                <span>
                                  {name}
                                  {offering && <span className="block text-xs text-secondary">{`${TYPES[offering.offering_type]} · ${scopeName(detail, offering)}`}</span>}
                                </span>
                                {editable && g.status === "ACTIVE" && (
                                  <Button onClick={() => setOpen({ kind: "remove-member", row: g, member: item, name })} aria-label={`Remove ${name} from ${g.name}`}>
                                    Remove
                                  </Button>
                                )}
                              </li>
                            );
                          })}
                        </ul>
                      ),
                  },
                  { header: "Status", cell: (g) => state(g.status) },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (g) =>
                      editable && g.status === "ACTIVE" ? (
                        <span className="flex flex-wrap justify-end gap-2">
                          <Button onClick={() => setOpen({ kind: "member", row: g })} aria-label={`Add subject to ${g.name}`}>Add subject</Button>
                          <Button onClick={() => setOpen({ kind: "group", row: g })} aria-label={`Edit group ${g.name}`}>Edit</Button>
                          <Button variant="danger" onClick={() => setOpen({ kind: "retire-group", row: g })} aria-label={`Retire group ${g.name}`}>Retire</Button>
                        </span>
                      ) : (
                        <span className="text-xs text-secondary">{editable ? "History" : "Read only"}</span>
                      ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>

      {open?.kind === "offering" && (
        <OfferingDialog {...dialogProps} offering={open.row} subjects={subjects.resource.state === "ready" ? subjects.resource.data.items : []} />
      )}
      {open?.kind === "group" && <GroupDialog {...dialogProps} group={open.row} />}
      {open?.kind === "member" && <MemberDialog {...dialogProps} group={open.row} offerings={rows} />}
      {open?.kind === "retire-offering" && (
        <ConfirmDialog
          title="Retire offering"
          confirmLabel="Retire offering"
          danger
          action={() => retireOffering(organizationId, schoolId, configId, open.row.id, open.row.row_version)}
          forbidden={FORBIDDEN}
          onDone={() => done("Offering retired. It stays on record.")}
          onClose={() => setOpen(null)}
          onConflict={refresh}
        >
          {subject(open.row)} will no longer be offered to {scopeName(detail, open.row)}, and is removed from its subject groups.
        </ConfirmDialog>
      )}
      {open?.kind === "remove-member" && (
        <ConfirmDialog
          title="Remove subject from group"
          confirmLabel="Remove from group"
          danger
          action={() => retireGroupItem(organizationId, schoolId, configId, open.row.id, open.member.id)}
          forbidden={FORBIDDEN}
          onDone={() => done(`${open.name} removed from ${open.row.name}.`)}
          onClose={() => setOpen(null)}
          onConflict={refresh}
        >
          {open.name} will no longer be part of {open.row.name}. Its curriculum offering stays.
        </ConfirmDialog>
      )}
      {open?.kind === "retire-group" && (
        <ConfirmDialog
          title="Retire subject group"
          confirmLabel="Retire group"
          danger
          action={() => retireGroup(organizationId, schoolId, configId, open.row.id, open.row.row_version)}
          forbidden={FORBIDDEN}
          onDone={() => done("Subject group retired. It stays on record.")}
          onClose={() => setOpen(null)}
          onConflict={refresh}
        >
          {open.row.name} will be retired. Its offerings stay in the curriculum.
        </ConfirmDialog>
      )}
    </div>
  );
}

interface DialogProps {
  organizationId: number;
  schoolId: number;
  detail: ConfigDetail;
  onClose: () => void;
  onSaved: (notice: string) => void;
}

function UnitSelect({ label, value, onChange, none, options }: { label: string; value: string; onChange: (v: string) => void; none: string; options: { id: number; name: string }[] }) {
  return (
    <FormField label={label} optional>
      {(p) => (
        <Select {...p} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{none}</option>
          {options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </Select>
      )}
    </FormField>
  );
}

function OfferingDialog({ organizationId, schoolId, detail, offering, subjects, onClose, onSaved }: DialogProps & { offering: Offering | null; subjects: Subject[] }) {
  const [f, setF] = useState({ subject: "", level: "", cls: "", stream: "", section: "", type: offering?.offering_type ?? ("MANDATORY" as OfferingType), order: String(offering?.display_order ?? 1) });
  const [error, setError] = useState<string | undefined>();
  const { pending, failure, run } = useAction();
  const cls = detail.classes.find((c) => String(c.id) === f.cls);
  const sections = detail.sections.filter((s) => String(s.class_id) === f.cls && (!f.stream || String(s.stream_id) === f.stream));

  async function submit() {
    if (!offering && !f.subject) {
      setError("Choose a subject.");
      return;
    }
    const order = Math.max(1, Number(f.order) || 1);
    const result = await run(() =>
      offering
        ? updateOffering(organizationId, schoolId, detail.config.id, offering.id, { expected_row_version: offering.row_version, offering_type: f.type, display_order: order })
        : createOffering(organizationId, schoolId, detail.config.id, {
            subject_id: Number(f.subject),
            level_id: f.cls ? null : whole(f.level),
            class_id: whole(f.cls),
            stream_id: whole(f.stream),
            section_id: whole(f.section),
            offering_type: f.type,
            display_order: order,
          }),
    );
    if (result?.ok) onSaved("Offering saved.");
  }

  return (
    <FormDialog title={offering ? "Edit offering" : "Add offering"} submitLabel={offering ? "Save changes" : "Add offering"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
      <p className="text-sm text-secondary">
        {offering
          ? `${offering.subject_name_snapshot} for ${scopeName(detail, offering)}. Subject and scope cannot change; retire and add another.`
          : `Configuration: ${detail.config.name}, version ${detail.config.version_number}. Leave the scope empty for the whole configuration.`}
      </p>
      {!offering && (
        <>
          <FormField label="Subject" error={error}>
            {(p) => (
              <Select {...p} value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })}>
                <option value="">Choose</option>
                {subjects.filter((s) => s.status === "ACTIVE").map((s) => <option key={s.id} value={s.id}>{s.name} ({s.subject_code})</option>)}
              </Select>
            )}
          </FormField>
          <div className="grid gap-4 sm:grid-cols-2">
            {!f.cls && detail.levels.length > 0 && <UnitSelect label="Level" value={f.level} onChange={(level) => setF({ ...f, level })} none="Any level" options={detail.levels} />}
            <UnitSelect label="Class" value={f.cls} onChange={(v) => setF({ ...f, cls: v, level: "", stream: "", section: "" })} none="Any class" options={detail.classes} />
            {detail.streams.length > 0 && (!cls || cls.allows_streams) && (
              <UnitSelect label="Stream" value={f.stream} onChange={(stream) => setF({ ...f, stream, section: "" })} none="Any stream" options={detail.streams} />
            )}
            {sections.length > 0 && <UnitSelect label="Section" value={f.section} onChange={(section) => setF({ ...f, section })} none="All sections" options={sections} />}
          </div>
        </>
      )}
      <FormField label="Offering type">
        {(p) => (
          <Select {...p} value={f.type} onChange={(e) => setF({ ...f, type: e.target.value as OfferingType })}>
            {Object.entries(TYPES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
        )}
      </FormField>
      <FormField label="Display order">{(p) => <Input {...p} type="number" min={1} value={f.order} onChange={(e) => setF({ ...f, order: e.target.value })} />}</FormField>
    </FormDialog>
  );
}

function GroupDialog({ organizationId, schoolId, detail, group, onClose, onSaved }: DialogProps & { group: SubjectGroup | null }) {
  const [f, setF] = useState({
    code: group?.group_code ?? "",
    name: group?.name ?? "",
    kind: group?.group_kind ?? ("ELECTIVE_GROUP" as GroupKind),
    cls: "",
    stream: "",
    min: String(group?.min_select ?? 1),
    max: String(group?.max_select ?? 1),
    order: String(group?.display_order ?? 1),
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const cls = detail.classes.find((c) => String(c.id) === f.cls);

  async function submit() {
    const p: Record<string, string> = {};
    if (!group && !f.code.trim()) p.code = "Enter a code.";
    if (!f.name.trim()) p.name = "Enter a name.";
    const min = Number(f.min);
    const max = Number(f.max);
    if (!Number.isInteger(min) || !Number.isInteger(max) || min < 0 || max < 1 || max < min) p.max = "Use whole numbers, with at most not below at least.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const values = { name: f.name.trim(), min_select: min, max_select: max, display_order: Math.max(1, Number(f.order) || 1) };
    const result = await run(() =>
      group
        ? updateGroup(organizationId, schoolId, detail.config.id, group.id, { expected_row_version: group.row_version, ...values })
        : createGroup(organizationId, schoolId, detail.config.id, { group_code: f.code.trim(), group_kind: f.kind, class_id: whole(f.cls), stream_id: whole(f.stream), ...values }),
    );
    if (result?.ok) onSaved(`Subject group ${result.data.name} saved.`);
  }

  return (
    <FormDialog title={group ? `Edit ${group.name}` : "Add subject group"} submitLabel={group ? "Save changes" : "Add group"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
      {!group && (
        <FormField label="Group code" hint="Letters, digits, hyphen or underscore" error={errors.code}>
          {(p) => <Input {...p} maxLength={40} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}
        </FormField>
      )}
      <FormField label="Group name" error={errors.name}>{(p) => <Input {...p} maxLength={160} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</FormField>
      {!group && (
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Group kind">
            {(p) => (
              <Select {...p} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value as GroupKind })}>
                {Object.entries(KINDS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
            )}
          </FormField>
          <UnitSelect label="Class" value={f.cls} onChange={(v) => setF({ ...f, cls: v, stream: "" })} none="Any class" options={detail.classes} />
          {detail.streams.length > 0 && (!cls || cls.allows_streams) && (
            <UnitSelect label="Stream" value={f.stream} onChange={(stream) => setF({ ...f, stream })} none="Any stream" options={detail.streams} />
          )}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField label="At least">{(p) => <Input {...p} type="number" min={0} value={f.min} onChange={(e) => setF({ ...f, min: e.target.value })} />}</FormField>
        <FormField label="At most" error={errors.max}>{(p) => <Input {...p} type="number" min={1} value={f.max} onChange={(e) => setF({ ...f, max: e.target.value })} />}</FormField>
        <FormField label="Display order">{(p) => <Input {...p} type="number" min={1} value={f.order} onChange={(e) => setF({ ...f, order: e.target.value })} />}</FormField>
      </div>
    </FormDialog>
  );
}

function MemberDialog({ organizationId, schoolId, detail, group, offerings, onClose, onSaved }: DialogProps & { group: SubjectGroup; offerings: Offering[] }) {
  const [offering, setOffering] = useState("");
  const [error, setError] = useState<string | undefined>();
  const { pending, failure, run } = useAction();
  const eligible = offerings.filter((o) => o.status === "ACTIVE" && !group.items.some((i) => i.offering_id === o.id) && (group.group_kind !== "MANDATORY_SET" || o.offering_type === "MANDATORY"));

  async function submit() {
    if (!offering) {
      setError("Choose an offering.");
      return;
    }
    const result = await run(() => addGroupItem(organizationId, schoolId, detail.config.id, group.id, Number(offering), 1));
    if (result?.ok) onSaved(`Subject added to ${group.name}.`);
  }

  return (
    <FormDialog title={`Add subject to ${group.name}`} submitLabel="Add to group" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
      {eligible.length === 0 && <Notice tone="warning">No other eligible offering. Add a curriculum offering first.</Notice>}
      <FormField label="Curriculum offering" error={error}>
        {(p) => (
          <Select {...p} value={offering} onChange={(e) => setOffering(e.target.value)}>
            <option value="">Choose</option>
            {eligible.map((o) => <option key={o.id} value={o.id}>{o.subject_name_snapshot} · {scopeName(detail, o)}</option>)}
          </Select>
        )}
      </FormField>
    </FormDialog>
  );
}
