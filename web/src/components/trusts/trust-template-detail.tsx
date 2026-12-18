"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  DataTable,
  DetailList,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Textarea,
} from "@/design-system";
import type { Organization } from "@/lib/api/organizations";
import {
  getTemplate,
  getVersion,
  newDraftVersion,
  publishVersion,
  retireTemplate,
  updateDraft,
  updateTemplate,
  type Structure,
  type Template,
  type TemplateDetail,
  type VersionDetail,
  type VersionSummary,
} from "@/lib/api/trust-templates";
import { useResource } from "@/lib/use-resource";

import { dayLabel, humanize } from "./legal-common";
import { cleanStructure, StructureEditor, StructureView } from "./template-structure";

export const isProduct = (t: Template) => t.organization_id === null;

export function OwnerBadge({ template }: { template: Template }) {
  return isProduct(template) ? <Badge tone="blue">Product-provided, read-only</Badge> : <Badge tone="grey">Trust-created</Badge>;
}

const LIFECYCLE: Record<string, { label: string; tone: "green" | "amber" | "grey" }> = {
  DRAFT: { label: "Draft", tone: "amber" },
  PUBLISHED: { label: "Published", tone: "green" },
  RETIRED: { label: "Retired", tone: "grey" },
};
export function LifecycleBadge({ state }: { state: string }) {
  const l = LIFECYCLE[state];
  return <Badge tone={l?.tone ?? "grey"}>{l?.label ?? humanize(state)}</Badge>;
}

export function TemplateDetailView({
  trust,
  templateId,
  canManage,
  onBack,
  initialNotice = null,
}: {
  trust: Organization;
  templateId: number;
  canManage: boolean;
  onBack: () => void;
  initialNotice?: string | null;
}) {
  const [versionId, setVersionId] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(initialNotice);
  const [dialog, setDialog] = useState<"edit" | "retire" | "draft" | null>(null);
  const res = useResource(() => getTemplate(trust.id, templateId), `tpl-${trust.id}-${templateId}`);

  async function changed(message: string) {
    setDialog(null);
    setNotice(message);
    await res.reload();
  }

  if (versionId !== null && res.resource.state === "ready") {
    const detail = res.resource.data;
    return (
      <VersionView
        trust={trust}
        template={detail.template}
        summary={detail.versions.find((v) => v.id === versionId)}
        versionId={versionId}
        canManage={canManage}
        onBack={() => {
          setVersionId(null);
          void res.reload();
        }}
        onNotice={setNotice}
      />
    );
  }

  return (
    <div className="space-y-4">
      <Button onClick={onBack}>Back to templates</Button>
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={res.resource} onRetry={res.retry} label="Loading template">
        {(detail: TemplateDetail) => {
          const t = detail.template;
          const mine = !isProduct(t);
          const open = t.status === "ACTIVE";
          const manage = canManage && mine && open;
          // The detail endpoint carries no published-version summary, so it comes from the versions.
          const published = detail.versions.filter((v) => v.lifecycle === "PUBLISHED").sort((a, b) => b.version_number - a.version_number);
          const latest = published[0];
          const hasDraft = detail.versions.some((v) => v.lifecycle === "DRAFT");
          return (
            <div className="space-y-5">
              <Section
                title={t.name}
                actions={
                  manage ? (
                    <span className="flex flex-wrap gap-2">
                      <Button onClick={() => setDialog("edit")}>Edit details</Button>
                      {!hasDraft && latest && <Button onClick={() => setDialog("draft")}>New draft version</Button>}
                      <Button onClick={() => setDialog("retire")}>Retire template</Button>
                    </span>
                  ) : undefined
                }
              >
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-2">
                    <OwnerBadge template={t} />
                    <LifecycleBadge state={open ? (latest ? "PUBLISHED" : "DRAFT") : "RETIRED"} />
                    {open && hasDraft && latest && <Badge tone="amber">Draft in progress</Badge>}
                  </div>
                  {!mine && <Notice>Product-provided templates cannot be changed. Copy one into a Trust template to adapt it.</Notice>}
                  {!open && (
                    <Notice>
                      This template is retired. It cannot be adopted again and cannot be edited. Its versions and the
                      configurations Schools already adopted are kept unchanged.
                    </Notice>
                  )}
                  <DetailList
                    items={[
                      ["Code", t.template_code],
                      ["Description", t.description],
                      ["Latest published version", latest ? `Version ${latest.version_number}` : "None yet"],
                      ["Retired on", dayLabel(t.retired_at)],
                    ]}
                  />
                  <p className="text-xs text-secondary">
                    Publishing a later version never changes a configuration a School has already adopted: adoption copies the
                    records into the School’s own configuration.
                  </p>
                </div>
              </Section>

              <Section title="Versions">
                <DataTable
                  label="Template versions"
                  rows={[...detail.versions].sort((a, b) => b.version_number - a.version_number)}
                  rowKey={(v) => v.id}
                  columns={[
                    { header: "Version", cell: (v: VersionSummary) => `Version ${v.version_number}` },
                    { header: "Label", cell: (v: VersionSummary) => v.version_label },
                    { header: "State", cell: (v: VersionSummary) => <LifecycleBadge state={v.lifecycle} /> },
                    { header: "Origin", cell: (v: VersionSummary) => humanize(v.origin_kind) },
                    { header: "Change note", cell: (v: VersionSummary) => v.change_note },
                    { header: "Published", nowrap: true, cell: (v: VersionSummary) => dayLabel(v.published_at) },
                    {
                      header: "Actions",
                      align: "right",
                      cell: (v: VersionSummary) => (
                        <Button onClick={() => setVersionId(v.id)} aria-label={`${v.lifecycle === "DRAFT" && manage ? "Edit" : "Open"} version ${v.version_number}`}>
                          {v.lifecycle === "DRAFT" && manage ? "Edit" : "Open"}
                        </Button>
                      ),
                    },
                  ]}
                />
              </Section>

              {dialog === "edit" && <EditDialog trust={trust} t={t} onClose={() => setDialog(null)} onDone={() => changed("Template details saved.")} onStale={() => void res.reload()} />}
              {dialog === "retire" && <RetireDialog trust={trust} t={t} onClose={() => setDialog(null)} onDone={() => changed("Template retired. Its history and the adopted configurations are kept.")} onStale={() => void res.reload()} />}
              {dialog === "draft" && latest && <DraftDialog trust={trust} t={t} from={latest} onClose={() => setDialog(null)} onDone={(id) => { void changed("A new draft was created from the published version. The published version is unchanged."); setVersionId(id); }} />}
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}

function EditDialog({ trust, t, onClose, onDone, onStale }: { trust: Organization; t: Template; onClose: () => void; onDone: () => void; onStale: () => void }) {
  const [name, setName] = useState(t.name);
  const [description, setDescription] = useState(t.description ?? "");
  const [error, setError] = useState("");
  const { pending, failure, run } = useAction();
  async function submit() {
    if (!name.trim()) return setError("Enter the template name.");
    setError("");
    const body: Parameters<typeof updateTemplate>[2] = { expected_row_version: t.row_version };
    if (name.trim() !== t.name) body.name = name.trim();
    if (description.trim() !== (t.description ?? "")) body.description = description.trim() || null;
    const r = await run(() => updateTemplate(trust.id, t.id, body));
    if (r?.ok) onDone();
    else if (r?.kind === "conflict") onStale();
  }
  return (
    <FormDialog title="Edit template details" submitLabel="Save changes" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden="You do not have permission to change templates." onReload={onStale} />
      <FormField label="Name" error={error}>{(p) => <Input {...p} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}</FormField>
      <FormField label="Description" optional>{(p) => <Textarea {...p} rows={3} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />}</FormField>
    </FormDialog>
  );
}

function RetireDialog({ trust, t, onClose, onDone, onStale }: { trust: Organization; t: Template; onClose: () => void; onDone: () => void; onStale: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const { pending, failure, run } = useAction();
  async function submit() {
    if (!reason.trim()) return setError("Say why this template is being retired.");
    setError("");
    const r = await run(() => retireTemplate(trust.id, t.id, { expected_row_version: t.row_version, reason: reason.trim() }));
    if (r?.ok) onDone();
    else if (r?.kind === "conflict") onStale();
  }
  return (
    <FormDialog title="Retire template" submitLabel="Retire template" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Retiring “{t.name}” stops Schools from adopting it. Nothing is deleted: its versions and history stay, and the
        configurations Schools have already adopted are not changed or removed. A retired template cannot be edited.
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to retire templates." onReload={onStale} />
      <FormField label="Reason" error={error}>{(p) => <Textarea {...p} rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />}</FormField>
    </FormDialog>
  );
}

function DraftDialog({ trust, t, from, onClose, onDone }: { trust: Organization; t: Template; from: VersionSummary; onClose: () => void; onDone: (versionId: number) => void }) {
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const { pending, failure, run } = useAction();
  async function submit() {
    const r = await run(() => newDraftVersion(trust.id, t.id, { from_version_id: from.id, version_label: label.trim() || null, change_note: note.trim() || null }));
    if (r?.ok) onDone(r.data.id);
  }
  return (
    <FormDialog title="New draft version" submitLabel="Create draft" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The draft starts as a copy of published version {from.version_number}. That published version stays exactly as it is. Only one draft can exist at a time.
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to create versions." />
      <FormField label="Version label" optional>{(p) => <Input {...p} maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />}</FormField>
      <FormField label="Change note" optional>{(p) => <Textarea {...p} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}</FormField>
    </FormDialog>
  );
}

function VersionView({
  trust, template, summary, versionId, canManage, onBack, onNotice,
}: {
  trust: Organization;
  template: Template;
  summary: VersionSummary | undefined;
  versionId: number;
  canManage: boolean;
  onBack: () => void;
  onNotice: (m: string) => void;
}) {
  const res = useResource(() => getVersion(trust.id, template.id, versionId), `tplv-${trust.id}-${template.id}-${versionId}`);
  // Kept here: the body is remounted with each new server row version, which would drop it.
  const [saved, setSaved] = useState<string | null>(null);
  return (
    <div className="space-y-4">
      <Button onClick={onBack}>Back to {template.name}</Button>
      <ResourceView resource={res.resource} onRetry={res.retry} label="Loading version">
        {(v: VersionDetail) => (
          <VersionBody
            key={`${v.id}-${v.row_version}`}
            trust={trust}
            template={template}
            version={v}
            canEdit={canManage && !isProduct(template) && template.status === "ACTIVE" && v.lifecycle === "DRAFT"}
            reload={async () => { await res.reload(); }}
            onNotice={onNotice}
            saved={saved}
            setSaved={setSaved}
            summary={summary}
          />
        )}
      </ResourceView>
    </div>
  );
}

function VersionBody({
  trust, template, version, canEdit, reload, onNotice, saved, setSaved,
}: {
  trust: Organization;
  template: Template;
  version: VersionDetail;
  canEdit: boolean;
  reload: () => Promise<void>;
  onNotice: (m: string) => void;
  saved: string | null;
  setSaved: (m: string | null) => void;
  summary: VersionSummary | undefined;
}) {
  const [structure, setStructure] = useState<Structure>(() => structuredClone(version.structure ?? {}));
  const [label, setLabel] = useState(version.version_label);
  const [note, setNote] = useState(version.change_note ?? "");
  const [publishing, setPublishing] = useState(false);
  const save = useAction();
  const dirty =
    JSON.stringify(cleanStructure(structure)) !== JSON.stringify(cleanStructure(version.structure ?? {})) ||
    label !== version.version_label ||
    note !== (version.change_note ?? "");

  async function onSave() {
    const r = await save.run(() =>
      updateDraft(trust.id, template.id, version.id, {
        expected_row_version: version.row_version,
        structure: cleanStructure(structure),
        version_label: label.trim() || null,
        change_note: note.trim() || null,
      }),
    );
    if (r?.ok) {
      setSaved("Draft saved.");
      await reload();
    } else if (r?.kind === "conflict") await reload();
  }

  return (
    <div className="space-y-5">
      {saved && <Notice tone="success">{saved}</Notice>}
      <Section
        title={`${template.name}: version ${version.version_number}`}
        actions={
          canEdit ? (
            <span className="flex flex-wrap gap-2">
              <Button variant="primary" disabled={save.pending || !dirty} onClick={() => void onSave()}>
                {save.pending ? "Saving…" : "Save draft"}
              </Button>
              <Button disabled={dirty || save.pending} onClick={() => setPublishing(true)} aria-describedby="publish-hint">
                Publish version
              </Button>
            </span>
          ) : undefined
        }
      >
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <OwnerBadge template={template} />
            <LifecycleBadge state={version.lifecycle} />
            <Badge tone="grey">{`Origin: ${humanize(version.origin_kind)}`}</Badge>
          </div>
          {canEdit && dirty && <p id="publish-hint" className="text-xs text-secondary">Save the draft before publishing.</p>}
          {!canEdit && version.lifecycle !== "DRAFT" && (
            <Notice>
              This version is {version.lifecycle === "PUBLISHED" ? "published" : "closed"} and immutable. It can be read but not changed.
              {template.status === "ACTIVE" && !isProduct(template) && " To change the content, create a new draft version from the template page."}
            </Notice>
          )}
          {!canEdit && version.lifecycle === "DRAFT" && <Notice>You can read this draft. Changing it needs the template management permission.</Notice>}
          <ActionError failure={save.failure} forbidden="You do not have permission to change this draft." onReload={() => void reload()} />
          {version.validation_errors.length > 0 && (
            <Notice tone="error">
              <span className="block font-medium">This version does not yet pass the server’s checks:</span>
              <ul className="list-disc pl-5">
                {version.validation_errors.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            </Notice>
          )}
          {canEdit ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label="Version label">{(p) => <Input {...p} maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />}</FormField>
              <FormField label="Change note" optional>{(p) => <Input {...p} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}</FormField>
            </div>
          ) : (
            <DetailList
              items={[
                ["Label", version.version_label],
                ["Change note", version.change_note],
                ["Published", dayLabel(version.published_at)],
              ]}
            />
          )}
          <p className="text-xs text-secondary">{version.disclaimer}</p>
        </div>
      </Section>

      <Section title="Configuration content">
        {canEdit ? (
          <StructureEditor structure={structure} onChange={(s) => { setStructure(s); setSaved(null); }} disabled={save.pending} />
        ) : (
          <StructureView structure={version.structure ?? {}} />
        )}
      </Section>

      {publishing && (
        <ConfirmDialog
          title="Publish this version"
          confirmLabel="Publish version"
          action={() => publishVersion(trust.id, template.id, version.id, version.row_version)}
          forbidden="You do not have permission to publish templates."
          onDone={() => {
            setPublishing(false);
            const message = `Version ${version.version_number} of ${template.name} is published and can no longer be changed.`;
            setSaved(message);
            onNotice(message);
            void reload();
          }}
          onClose={() => setPublishing(false)}
          onConflict={() => void reload()}
        >
          You are publishing <strong>{template.name}</strong>, <strong>version {version.version_number}</strong> (“{version.version_label}”).
          A published version is immutable: it can never be edited, only replaced by a later version. Schools can then adopt
          it; adoption copies the records into the School’s own configuration, and later versions never change what a School
          has already adopted. The server checks the content before publishing and refuses an invalid or empty template.
        </ConfirmDialog>
      )}
    </div>
  );
}
