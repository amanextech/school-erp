"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Checkbox } from "@/design-system";
import { getSchool } from "@/lib/api/organizations";
import {
  adoptTemplate,
  listPublishedForSchool,
  listSchoolAdoptions,
  previewAdoption,
  type Adoption,
  type AdoptionInput,
  type AdoptionPlan,
  type PublishedTemplate,
} from "@/lib/api/trust-templates";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { dayLabel, humanize, todayIn } from "./legal-common";
import { useTrust } from "./trust-shell";

const PAGE = 20;

export function AdoptionTable({ rows, showSchool }: { rows: Adoption[]; showSchool?: boolean }) {
  return (
    <DataTable
      label="Template adoptions"
      rows={rows}
      rowKey={(r) => r.config_id}
      columns={[
        { header: "Template", cell: (r) => <span className="text-left">{r.template_name}<span className="block text-xs text-secondary">{r.template_code}</span></span> },
        { header: "Version adopted", cell: (r) => `Version ${r.template_version_number}` },
        ...(showSchool ? [{ header: "School", cell: (r: Adoption) => `School #${r.school_id}` }] : []),
        { header: "School configuration", cell: (r) => <span className="text-left">{r.config_code}<span className="block text-xs text-secondary">Version {r.config_version_number} · {humanize(r.config_status)}</span></span> },
        { header: "Outcome", cell: (r) => humanize(r.outcome) },
        { header: "Adopted", nowrap: true, cell: (r) => dayLabel(r.adopted_at) },
      ]}
    />
  );
}

const REASONS: Record<string, string> = {
  EXISTS_DIFFERENT: "A School record with this code exists with a different name or category.",
  EXISTS_NOT_ACTIVE: "A School record with this code exists but is not active.",
  EXISTS_INACTIVE: "A School record with this code exists but is inactive.",
  ACTIVE_OVERLAP_LOCKED: "An active, locked configuration with this code already covers these dates.",
  ACTIVE_OVERLAP: "An active configuration with this code already covers these dates.",
};

const COUNT_LABELS: Record<string, string> = {
  departments: "departments", teaching_mediums: "teaching mediums", subjects: "subjects", streams: "streams",
  levels: "levels", classes: "classes", sections: "sections", medium_assignments: "medium assignments",
  curriculum_offerings: "curriculum offerings", subject_groups: "subject groups",
};

const counts = (o: Record<string, number>) =>
  Object.entries(o).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${COUNT_LABELS[k] ?? humanize(k).toLowerCase()}`);

/** Published Trust templates available to one School, with adoption and its history. */
export function SchoolTrustTemplates({ schoolId: propSchoolId }: { schoolId?: number } = {}) {
  const params = useParams<{ schoolId?: string }>();
  const schoolId = propSchoolId ?? Number(params.schoolId);
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const canAdopt = can("academic.manage", schoolId);
  const [adopting, setAdopting] = useState<PublishedTemplate | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [offset, setOffset] = useState(0);
  const school = useResource(() => getSchool(trust.id, schoolId), `tpl-school-${trust.id}-${schoolId}`);
  const schoolName = school.resource.state === "ready" ? school.resource.data.display_name : `School #${schoolId}`;

  const published = useResource(() => listPublishedForSchool(trust.id, schoolId, { limit: PAGE, offset }), `tpl-pub-${trust.id}-${schoolId}-${offset}-${version}`);
  const history = useResource(() => listSchoolAdoptions(trust.id, schoolId, { limit: PAGE }), `tpl-hist-${trust.id}-${schoolId}-${version}`);

  return (
    <div className="space-y-5">
      {!canAdopt && <Notice>You can view the templates available to this School. Adopting one needs the academic management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <Section title={`Trust templates available to ${schoolName}`}>
        <div className="space-y-3">
          <Notice>
            Only published templates are listed. Adopting a template copies its records into this School’s own configuration.
            The School then owns that configuration: later versions or retirement of the template never change it.
          </Notice>
          <ResourceView resource={published.resource} onRetry={published.retry} label="Loading templates">
            {(page) =>
              page.items.length === 0 ? (
                <EmptyState title="No published templates">The Trust has not published a template for Schools yet.</EmptyState>
              ) : (
                <div className="space-y-3">
                  <DataTable
                    label="Published Trust templates"
                    rows={page.items}
                    rowKey={(r) => r.template_id}
                    columns={[
                      { header: "Template", cell: (r) => <span className="text-left"><span className="font-medium text-heading">{r.name}</span><span className="block text-xs text-secondary">{r.template_code}</span>{r.description && <span className="block max-w-sm text-xs text-secondary">{r.description}</span>}</span> },
                      { header: "Published version", cell: (r) => <span className="text-left"><Badge tone="green">Published</Badge> Version {r.version_number}{r.version_label && <span className="block text-xs text-secondary">{r.version_label}</span>}</span> },
                      {
                        header: "Actions",
                        align: "right",
                        cell: (r) =>
                          canAdopt && r.version_id !== null ? (
                            <Button onClick={() => setAdopting(r)} aria-label={`Preview adoption of ${r.name}`}>Preview and adopt</Button>
                          ) : (
                            <span className="text-xs text-secondary">View only</span>
                          ),
                      },
                    ]}
                  />
                  <div className="flex items-center justify-between text-sm text-secondary">
                    <span>{offset + 1}–{offset + page.items.length} of {page.total}</span>
                    <span className="flex gap-2">
                      <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</Button>
                      <Button disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>Next</Button>
                    </span>
                  </div>
                </div>
              )
            }
          </ResourceView>
        </div>
      </Section>

      <Section title="Adoption history">
        <ResourceView resource={history.resource} onRetry={history.retry} label="Loading adoption history">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="Nothing adopted yet">This School has not adopted a Trust template.</EmptyState>
            ) : (
              <AdoptionTable rows={page.items} />
            )
          }
        </ResourceView>
      </Section>

      {adopting && (
        <AdoptDialog
          orgId={trust.id}
          schoolId={schoolId}
          schoolName={schoolName}
          template={adopting}
          timezone={trust.timezone}
          onClose={() => setAdopting(null)}
          onDone={(message) => {
            setAdopting(null);
            setNotice(message);
            setVersion((v) => v + 1);
          }}
        />
      )}
    </div>
  );
}

function AdoptDialog({
  orgId, schoolId, schoolName, template, timezone, onClose, onDone,
}: {
  orgId: number;
  schoolId: number;
  schoolName: string;
  template: PublishedTemplate;
  timezone: string;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [f, setF] = useState({ code: "", name: template.name, from: todayIn(timezone), to: "", activate: false });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<AdoptionPlan | null>(null);
  const [confirming, setConfirming] = useState(false);
  const { pending, failure, run } = useAction();

  const input = (): AdoptionInput => ({
    template_version_id: template.version_id!,
    config_code: f.code.trim(),
    name: f.name.trim() || template.name,
    effective_from: f.from,
    effective_to: f.to || null,
    activate: f.activate,
  });
  const change = (patch: Partial<typeof f>) => {
    setF({ ...f, ...patch });
    setPlan(null); // a preview only describes the values it was made with
  };

  async function preview() {
    const p: Record<string, string> = {};
    if (!f.code.trim()) p.code = "Enter a code for the new School configuration.";
    if (!f.from) p.from = "Enter the date it takes effect.";
    if (f.to && f.from && f.to <= f.from) p.to = "The end date must be after the start date.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const r = await run(() => previewAdoption(orgId, schoolId, input()));
    if (r?.ok) setPlan(r.data);
  }

  return (
    <>
      <FormDialog
        title={`Adopt “${template.name}”`}
        submitLabel={plan ? (plan.can_adopt ? "Adopt template" : "Cannot adopt") : "Preview adoption"}
        pending={pending}
        onSubmit={() => (plan ? (plan.can_adopt ? setConfirming(true) : undefined) : void preview())}
        onClose={onClose}
      >
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-secondary">Target School</dt><dd className="font-medium">{schoolName}</dd></div>
          <div><dt className="text-xs text-secondary">Template version</dt><dd className="font-medium">{template.name}, version {template.version_number}</dd></div>
        </dl>
        <ActionError failure={failure} forbidden="You do not have permission to adopt templates for this School." />
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="New configuration code" error={errors.code} hint="Names the School’s own configuration">{(p) => <Input {...p} maxLength={40} value={f.code} onChange={(e) => change({ code: e.target.value })} />}</FormField>
          <FormField label="Configuration name">{(p) => <Input {...p} maxLength={160} value={f.name} onChange={(e) => change({ name: e.target.value })} />}</FormField>
          <FormField label="Effective from" error={errors.from}>{(p) => <Input {...p} type="date" value={f.from} onChange={(e) => change({ from: e.target.value })} />}</FormField>
          <FormField label="Effective to" optional error={errors.to}>{(p) => <Input {...p} type="date" value={f.to} onChange={(e) => change({ to: e.target.value })} />}</FormField>
        </div>
        <Checkbox checked={f.activate} onChange={(e) => change({ activate: e.target.checked })}>
          Activate the configuration when adopted
        </Checkbox>
        {plan && <PlanView plan={plan} />}
        {!plan && <p className="text-xs text-secondary">Preview first: nothing is written until you adopt and confirm.</p>}
      </FormDialog>
      {confirming && plan && (
        <ConfirmDialog
          title="Confirm adoption"
          confirmLabel="Adopt into School"
          action={() => adoptTemplate(orgId, schoolId, input())}
          forbidden="You do not have permission to adopt templates for this School."
          onDone={(result) => onDone(`Adopted into ${schoolName} as configuration ${result.config_code} (version ${result.version_number}).`)}
          onClose={() => setConfirming(false)}
          onConflict={() => {
            setConfirming(false);
            setPlan(null);
          }}
        >
          You are adopting <strong>{plan.template_name}</strong>, <strong>version {plan.template_version_number}</strong>, into{" "}
          <strong>{schoolName}</strong> as configuration <strong>{f.code.trim()}</strong>. The records are copied into the School’s own
          configuration; the School owns them afterwards and later changes to the template never update them. Nothing existing is
          overwritten or merged: if anything conflicts, the whole adoption is refused.
        </ConfirmDialog>
      )}
    </>
  );
}

function PlanView({ plan }: { plan: AdoptionPlan }) {
  const create = counts(plan.will_create);
  const reuse = counts(plan.will_reuse);
  return (
    <div className="space-y-2 rounded-control border border-line p-3 text-sm" aria-label="Adoption preview">
      <p className="font-medium">
        Preview: {plan.template_name}, version {plan.template_version_number}
        {plan.next_config_version ? ` → configuration version ${plan.next_config_version}` : ""}
      </p>
      <p><span className="font-medium">Will be created:</span> {create.length ? create.join(", ") : "nothing"}</p>
      <p><span className="font-medium">Existing School records reused:</span> {reuse.length ? reuse.join(", ") : "none"}</p>
      {plan.validation_errors.length > 0 && (
        <Notice tone="error">
          <ul className="list-disc pl-5">{plan.validation_errors.map((e) => <li key={e}>{e}</li>)}</ul>
        </Notice>
      )}
      {plan.conflicts.length > 0 ? (
        <Notice tone="error">
          <span className="block font-medium">This template cannot be adopted as things stand. Nothing will be changed or merged.</span>
          <ul className="list-disc pl-5">
            {plan.conflicts.map((c) => (
              <li key={`${c.kind}-${c.code}-${c.reason}`}>
                {humanize(c.kind)} <strong>{c.code}</strong>: {REASONS[c.reason] ?? humanize(c.reason)}
              </li>
            ))}
          </ul>
        </Notice>
      ) : plan.can_adopt ? (
        <Notice tone="success">No conflicts. This template can be adopted.</Notice>
      ) : null}
    </div>
  );
}
