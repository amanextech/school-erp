"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, PanelTabs, Section, Select, TabPanel, Textarea } from "@/design-system";
import {
  createTemplate,
  listSchoolConfigs,
  listProductTemplates,
  listTemplates,
  listTrustAdoptions,
  type ProductTemplate,
  type Template,
} from "@/lib/api/trust-templates";
import { pageSchools } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { AdoptionTable } from "./school-trust-templates";
import { dayLabel, humanize } from "./legal-common";
import { LifecycleBadge, OwnerBadge, TemplateDetailView } from "./trust-template-detail";
import { useTrust } from "./trust-shell";

type TabId = "trust" | "product" | "adoptions";
const TABS: { id: TabId; label: string }[] = [
  { id: "trust", label: "Trust Templates" },
  { id: "product", label: "Product Templates" },
  { id: "adoptions", label: "School Adoptions" },
];
const PAGE = 20;

/** Master templates of one Trust: product starters, Trust-owned templates and their adoptions. */
export function TrustTemplates() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const canManage = can("trust_template.manage");
  const [tab, setTab] = useState<TabId>("trust");
  const [selected, setSelected] = useState<number | null>(null);
  const [creating, setCreating] = useState<ProductTemplate | "blank" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);


  if (selected !== null) {
    return (
      <TemplateDetailView
        trust={trust}
        templateId={selected}
        canManage={canManage}
        initialNotice={notice}
        onBack={() => {
          setSelected(null);
          setNotice(null);
          setVersion((v) => v + 1);
        }}
      />
    );
  }

  return (
    <div className="space-y-5">
      <PanelTabs label="Master template sections" idPrefix="tpl" tabs={TABS} value={tab} onChange={setTab} />
      {!canManage && <Notice>You can view templates. Changing them needs the template management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <TabPanel idPrefix="tpl" id={tab}>
        {tab === "trust" && (
          <TrustList trustId={trust.id} canManage={canManage} version={version} onOpen={setSelected} onCreate={() => setCreating("blank")} />
        )}
        {tab === "product" && <ProductList trustId={trust.id} canManage={canManage} onCopy={setCreating} />}
        {tab === "adoptions" && <AdoptionsList trustId={trust.id} />}
      </TabPanel>
      {creating && (
        <CreateDialog
          trustId={trust.id}
          product={creating === "blank" ? null : creating}
          onClose={() => setCreating(null)}
          onDone={(t, excluded) => {
            setCreating(null);
            const left = excluded ? Object.entries(excluded).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${k.replaceAll("_", " ")}`) : [];
            setNotice(
              "Template created as a draft. Add its content, then publish it." +
                (left.length ? ` The snapshot left out: ${left.join(", ")}.` : ""),
            );
            setTab("trust");
            setVersion((v) => v + 1);
            setSelected(t.id);
          }}
        />
      )}
    </div>
  );
}

function TrustList({
  trustId, canManage, version, onOpen, onCreate,
}: {
  trustId: number;
  canManage: boolean;
  version: number;
  onOpen: (id: number) => void;
  onCreate: () => void;
}) {
  const [draft, setDraft] = useState({ q: "", status: "ACTIVE" });
  const [applied, setApplied] = useState(draft);
  const [offset, setOffset] = useState(0);
  const list = useResource(
    () => listTemplates(trustId, { q: applied.q.trim() || undefined, status: applied.status, limit: PAGE, offset }),
    `tpl-list-${trustId}-${JSON.stringify(applied)}-${offset}-${version}`,
  );
  return (
    <Section title="Trust templates" actions={canManage ? <Button variant="primary" onClick={onCreate}>Create template</Button> : undefined}>
      <div className="space-y-4">
        <form
          aria-label="Filter templates"
          className="grid gap-3 sm:grid-cols-3"
          onSubmit={(e) => {
            e.preventDefault();
            setOffset(0);
            setApplied(draft);
          }}
        >
          <FormField label="Search" hint="Name or code">{(p) => <Input {...p} maxLength={100} value={draft.q} onChange={(e) => setDraft({ ...draft, q: e.target.value })} />}</FormField>
          <FormField label="Status">
            {(p) => (
              <Select {...p} value={draft.status} onChange={(e) => setDraft({ ...draft, status: e.target.value })}>
                <option value="ACTIVE">Active</option>
                <option value="RETIRED">Retired</option>
              </Select>
            )}
          </FormField>
          <div className="flex items-end"><Button type="submit">Apply filters</Button></div>
        </form>
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading templates">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No templates">
                {canManage ? "Create a template, or copy a product template, to give your Schools an approved starting configuration." : "No templates match."}
              </EmptyState>
            ) : (
              <div className="space-y-3">
                <TemplateTable rows={page.items} onOpen={onOpen} />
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
  );
}

function TemplateTable({ rows, onOpen }: { rows: Template[]; onOpen: (id: number) => void }) {
  return (
    <DataTable
      label="Trust templates"
      rows={rows}
      rowKey={(r) => r.id}
      columns={[
        {
          header: "Template",
          cell: (r) => (
            <span className="text-left">
              <span className="font-medium text-heading">{r.name}</span>
              <span className="block text-xs text-secondary">{r.template_code}</span>
              {r.description && <span className="block max-w-sm text-xs text-secondary">{r.description}</span>}
            </span>
          ),
        },
        { header: "Ownership", cell: (r) => <OwnerBadge template={r} /> },
        {
          header: "Status",
          cell: (r) => (
            <span className="flex flex-col items-start gap-1">
              <LifecycleBadge state={r.status !== "ACTIVE" ? "RETIRED" : r.latest_published_version_id ? "PUBLISHED" : "DRAFT"} />
              {r.status === "ACTIVE" && r.has_draft && r.latest_published_version_id && <Badge tone="amber">Draft in progress</Badge>}
            </span>
          ),
        },
        {
          header: "Published version",
          cell: (r) => (r.latest_published_version_number ? `Version ${r.latest_published_version_number}` : <span className="text-secondary">None yet</span>),
        },
        { header: "Retired", nowrap: true, cell: (r) => dayLabel(r.retired_at) },
        { header: "Actions", align: "right", cell: (r) => <Button onClick={() => onOpen(r.id)} aria-label={`Open ${r.name}`}>Open</Button> },
      ]}
    />
  );
}

function ProductList({
  trustId, canManage, onCopy,
}: {
  trustId: number;
  canManage: boolean;
  onCopy: (p: ProductTemplate) => void;
}) {
  const list = useResource(() => listProductTemplates(trustId), `tpl-product-${trustId}`);
  return (
    <Section title="Product templates">
      <div className="space-y-3">
        <Notice>
          Product templates are provided with VEENAKSHARA as starting points. They are read-only and cannot be edited, retired
          or replaced. Copy one into a Trust template to adapt it; the copy is your own and the product template is unchanged.
        </Notice>
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading product templates">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No product templates">None are provided.</EmptyState>
            ) : (
              <DataTable
                label="Product templates"
                rows={data.items}
                rowKey={(r) => r.template_id}
                columns={[
                  { header: "Template", cell: (r) => <span className="text-left"><span className="font-medium text-heading">{r.name}</span><span className="block text-xs text-secondary">{r.template_code}</span></span> },
                  { header: "Ownership", cell: () => <Badge tone="blue">Product-provided, read-only</Badge> },
                  { header: "Version", cell: (r) => (r.version_number ? `Version ${r.version_number}` : "None") },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (r) => (
                      canManage && r.version_id !== null ? (
                        <Button onClick={() => onCopy(r)} aria-label={`Copy ${r.name}`}>Copy to Trust</Button>
                      ) : (
                        <span className="text-xs text-secondary">Read-only</span>
                      )
                    ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </div>
    </Section>
  );
}

function AdoptionsList({ trustId }: { trustId: number }) {
  const [offset, setOffset] = useState(0);
  const list = useResource(() => listTrustAdoptions(trustId, { limit: PAGE, offset }), `tpl-adoptions-${trustId}-${offset}`);
  return (
    <Section title="School adoptions">
      <div className="space-y-3">
        <Notice>
          Adoption copies a published template version into a School’s own configuration. Later versions or retirement of a
          template never change what a School adopted.
        </Notice>
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading adoptions">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No adoptions yet">No School has adopted a template.</EmptyState>
            ) : (
              <div className="space-y-3">
                <AdoptionTable rows={page.items} showSchool />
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
  );
}

function CreateDialog({
  trustId, product, onClose, onDone,
}: {
  trustId: number;
  product: ProductTemplate | null;
  onClose: () => void;
  onDone: (t: Template, excluded?: Record<string, number> | null) => void;
}) {
  const [f, setF] = useState({ code: "", name: product ? `${product.name} (copy)` : "", description: "", label: "", note: "" });
  const [source, setSource] = useState<"BLANK" | "SCHOOL_SNAPSHOT">("BLANK");
  const [schoolId, setSchoolId] = useState("");
  const [configId, setConfigId] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const snapshot = !product && source === "SCHOOL_SNAPSHOT";
  const schools = useResource(() => pageSchools(trustId, 100, 0), `tpl-snap-schools-${trustId}-${snapshot}`);
  const configs = useResource(
    async () =>
      snapshot && schoolId
        ? listSchoolConfigs(trustId, Number(schoolId))
        : { ok: true as const, data: { items: [], total: 0, limit: 100, offset: 0 } },
    `tpl-snap-configs-${trustId}-${schoolId}-${snapshot}`,
  );

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.code.trim()) p.code = "Enter a template code.";
    else if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(f.code.trim())) p.code = "Use letters, numbers, dots, dashes and underscores only.";
    if (!f.name.trim()) p.name = "Enter the template name.";
    if (snapshot && !schoolId) p.school = "Choose the School.";
    if (snapshot && schoolId && !configId) p.config = "Choose the configuration to copy.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const t = (v: string) => v.trim() || null;
    const r = await run(() =>
      createTemplate(trustId, {
        template_code: f.code.trim(),
        name: f.name.trim(),
        description: t(f.description),
        source_kind: product ? "PRODUCT_COPY" : snapshot ? "SCHOOL_SNAPSHOT" : "BLANK",
        product_version_id: product?.version_id ?? null,
        school_id: snapshot ? Number(schoolId) : null,
        config_id: snapshot ? Number(configId) : null,
        structure: product || snapshot ? null : {},
        version_label: t(f.label),
        change_note: t(f.note),
      }),
    );
    if (r?.ok) onDone(r.data.template, r.data.excluded);
  }

  return (
    <FormDialog title={product ? `Copy “${product.name}”` : "Create template"} submitLabel="Create draft" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        {product
          ? "This creates a Trust-owned template whose first draft is a copy of the product template. The product template is not changed."
          : snapshot
            ? "This creates a Trust-owned template whose first draft is a snapshot of one School’s configuration, as codes only: no people, campuses or transactions. The School’s configuration is not changed."
            : "This creates a Trust-owned template with an empty first draft. You add the content next, then publish it."}
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to create templates from this source." />
      {!product && (
        <FormField label="Start from">
          {(p) => (
            <Select {...p} value={source} onChange={(e) => { setSource(e.target.value as typeof source); setSchoolId(""); setConfigId(""); }}>
              <option value="BLANK">An empty template</option>
              <option value="SCHOOL_SNAPSHOT">A School’s configuration</option>
            </Select>
          )}
        </FormField>
      )}
      {snapshot && (
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="School" error={errors.school} hint="You need academic view access to this School">
            {(p) => (
              <Select {...p} value={schoolId} onChange={(e) => { setSchoolId(e.target.value); setConfigId(""); }}>
                <option value="">Choose a School</option>
                {schools.resource.state === "ready" && schools.resource.data.items.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
              </Select>
            )}
          </FormField>
          <FormField label="School configuration" error={errors.config}>
            {(p) => (
              <Select {...p} value={configId} disabled={!schoolId} onChange={(e) => setConfigId(e.target.value)}>
                <option value="">{schoolId ? "Choose a configuration" : "Choose a School first"}</option>
                {configs.resource.state === "ready" && configs.resource.data.items.map((c) => <option key={c.id} value={c.id}>{`${c.name} (${c.config_code}, version ${c.version_number}, ${humanize(c.status)})`}</option>)}
              </Select>
            )}
          </FormField>
          {configs.resource.state === "ready" && schoolId && configs.resource.data.items.length === 0 && (
            <p className="text-sm text-secondary sm:col-span-2">This School has no academic configuration to copy.</p>
          )}
          {configs.resource.state !== "ready" && configs.resource.state !== "loading" && schoolId && (
            <p className="text-sm text-secondary sm:col-span-2">The School’s configurations could not be loaded. You may not have academic view access to this School.</p>
          )}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Template code" error={errors.code} hint="Unique in your Trust">{(p) => <Input {...p} maxLength={40} value={f.code} onChange={set("code")} />}</FormField>
        <FormField label="Name" error={errors.name}>{(p) => <Input {...p} maxLength={160} value={f.name} onChange={set("name")} />}</FormField>
      </div>
      <FormField label="Description" optional>{(p) => <Textarea {...p} rows={2} maxLength={500} value={f.description} onChange={set("description")} />}</FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Version label" optional>{(p) => <Input {...p} maxLength={80} value={f.label} onChange={set("label")} />}</FormField>
        <FormField label="Change note" optional>{(p) => <Input {...p} maxLength={500} value={f.note} onChange={set("note")} />}</FormField>
      </div>
    </FormDialog>
  );
}
