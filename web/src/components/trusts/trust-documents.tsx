"use client";

import { useState } from "react";

import { ActionError, FailureState, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  Checkbox,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  Textarea,
} from "@/design-system";
import {
  createDocument,
  getDocOptions,
  listDocuments,
  type DocOptions,
  type TrustDocument,
} from "@/lib/api/trust-documents";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { categoryLabel, FileBadge, ValidityBadge, validityLabel } from "./document-common";
import { TrustDocumentDetail } from "./trust-document-detail";
import { dayLabel } from "./legal-common";
import { useTrust } from "./trust-shell";

const PAGE = 20;

/** The institutional document and compliance register of one Trust. */
export function TrustDocuments() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const canManage = can("trust_document.manage");
  const [selected, setSelected] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState({ q: "", category: "", validity: "", status: "ACTIVE", has_file: "", attention: false });
  const [applied, setApplied] = useState(draft);
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);

  const options = useResource(() => getDocOptions(trust.id), `doc-options-${trust.id}`);
  const key = `docs-${trust.id}-${JSON.stringify(applied)}-${offset}-${version}`;
  const list = useResource(
    () =>
      listDocuments(trust.id, {
        q: applied.q.trim() || undefined,
        category: applied.category || undefined,
        validity: applied.validity || undefined,
        status: applied.status,
        attention: applied.attention || undefined,
        has_file: applied.has_file === "" ? "" : applied.has_file === "yes",
        limit: PAGE,
        offset,
      }),
    key,
  );

  if (selected !== null && options.resource.state === "ready") {
    return (
      <TrustDocumentDetail
        trust={trust}
        documentId={selected}
        options={options.resource.data}
        canManage={canManage}
        canDownload={can("trust_document.download")}
        onBack={() => {
          setSelected(null);
          setVersion((v) => v + 1);
        }}
      />
    );
  }

  function apply() {
    setOffset(0);
    setApplied(draft);
  }

  const opts = options.resource.state === "ready" ? options.resource.data : null;

  return (
    <Section
      title="Documents & compliance"
      actions={
        canManage && opts ? (
          <Button variant="primary" onClick={() => setAdding(true)}>
            Add document
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-4">
        <Notice>
          This is the institution’s own record of its documents. Recording a document or its verification here is not
          verification by any government authority.
        </Notice>
        {!canManage && <Notice>You can view the register. Changing it needs the document management permission.</Notice>}
        {notice && <Notice tone="success">{notice}</Notice>}
        {options.resource.state === "failed" && (
          <FailureState failure={options.resource.failure} onRetry={options.retry} />
        )}
        <form
          className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            apply();
          }}
          aria-label="Filter documents"
        >
          <FormField label="Search" hint="Title or reference">
            {(props) => <Input {...props} maxLength={100} value={draft.q} onChange={(e) => setDraft({ ...draft, q: e.target.value })} />}
          </FormField>
          <FormField label="Category">
            {(props) => (
              <Select {...props} value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })}>
                <option value="">All categories</option>
                {(opts?.categories ?? []).map((c) => (
                  <option key={c} value={c}>{categoryLabel(c)}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Validity">
            {(props) => (
              <Select {...props} value={draft.validity} onChange={(e) => setDraft({ ...draft, validity: e.target.value })}>
                <option value="">All</option>
                {(opts?.validity_states ?? []).map((s) => (
                  <option key={s} value={s}>{validityLabel(s)}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="File">
            {(props) => (
              <Select {...props} value={draft.has_file} onChange={(e) => setDraft({ ...draft, has_file: e.target.value })}>
                <option value="">Any</option>
                <option value="yes">File attached</option>
                <option value="no">Metadata only</option>
              </Select>
            )}
          </FormField>
          <FormField label="Record status">
            {(props) => (
              <Select {...props} value={draft.status} onChange={(e) => setDraft({ ...draft, status: e.target.value })}>
                <option value="ACTIVE">Active</option>
                <option value="RETIRED">Retired</option>
                <option value="ALL">Active and retired</option>
              </Select>
            )}
          </FormField>
          <div className="flex items-end gap-3 sm:col-span-2">
            <Checkbox checked={draft.attention} onChange={(e) => setDraft({ ...draft, attention: e.target.checked })}>
              Needs attention (renewal due or expired)
            </Checkbox>
            <Button type="submit">Apply filters</Button>
          </div>
        </form>

        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading documents">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No documents">
                {canManage
                  ? "Add the institution’s legal, regulatory and compliance documents. A record can be kept without a file."
                  : "No documents match, or none have been recorded."}
              </EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Institutional documents"
                  rows={page.items}
                  rowKey={(r) => r.id}
                  columns={[
                    {
                      header: "Document",
                      cell: (r) => (
                        <span className="text-left">
                          <span className="font-medium text-heading">{r.title}</span>
                          <span className="block text-xs text-secondary">
                            {categoryLabel(r.category, r.category_label)}
                            {r.reference_number ? ` · Ref. ${r.reference_number}` : ""}
                          </span>
                        </span>
                      ),
                    },
                    { header: "Issuing authority", cell: (r) => r.issuing_authority },
                    { header: "Issued", nowrap: true, cell: (r) => dayLabel(r.issue_date) },
                    {
                      header: "Valid until",
                      nowrap: true,
                      cell: (r) => (r.expiry_date ? dayLabel(r.expiry_date) : <span className="text-secondary">No expiry date</span>),
                    },
                    {
                      header: "Status",
                      cell: (r) => (
                        <span className="flex flex-col items-start gap-1">
                          <ValidityBadge state={r.renewal_state} />
                          {r.status !== "ACTIVE" && r.renewal_state !== "RETIRED" && <Badge tone="grey">Retired</Badge>}
                        </span>
                      ),
                    },
                    {
                      header: "File",
                      cell: (r) => <FileBadge hasFile={r.has_file} version={r.current_version_number} />,
                    },
                    {
                      header: "Actions",
                      align: "right",
                      cell: (r) => (
                        <Button onClick={() => setSelected(r.id)} aria-label={`View ${r.title}`}>
                          View
                        </Button>
                      ),
                    },
                  ]}
                />
                <div className="flex items-center justify-between text-sm text-secondary">
                  <span>
                    {offset + 1}–{offset + page.items.length} of {page.total}
                  </span>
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
      {adding && opts && (
        <CreateDialog
          trustId={trust.id}
          options={opts}
          onClose={() => setAdding(false)}
          onDone={(doc) => {
            setAdding(false);
            setNotice(`Document recorded. ${doc.has_file ? "" : "It has no file yet; you can attach one from its details."}`.trim());
            setVersion((v) => v + 1);
          }}
        />
      )}
    </Section>
  );
}

function CreateDialog({
  trustId, options, onClose, onDone,
}: {
  trustId: number;
  options: DocOptions;
  onClose: () => void;
  onDone: (doc: TrustDocument) => void;
}) {
  const [f, setF] = useState({
    category: options.categories[0] ?? "",
    label: "",
    title: "",
    reference: "",
    authority: "",
    issue: "",
    effective: "",
    expiry: "",
    renewal: "",
    reminder: "",
    description: "",
    conditions: "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit() {
    const p: Record<string, string> = {};
    if (!f.title.trim()) p.title = "Enter the document title.";
    if (f.category === "CUSTOM" && !f.label.trim()) p.label = "Name the category.";
    if (f.issue && f.expiry && f.expiry < f.issue) p.expiry = "The expiry date cannot be before the issue date.";
    if (f.effective && f.expiry && f.expiry < f.effective) p.expiry = "The expiry date cannot be before the effective date.";
    if (f.reminder && (!/^\d+$/.test(f.reminder) || Number(f.reminder) > 3650)) p.reminder = "Enter a number of days between 0 and 3650.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const t = (v: string) => v.trim() || null;
    const result = await run(() =>
      createDocument(trustId, {
        category: f.category,
        category_label: f.category === "CUSTOM" ? t(f.label) : null,
        title: f.title.trim(),
        reference_number: t(f.reference),
        issuing_authority: t(f.authority),
        issue_date: f.issue || null,
        effective_from: f.effective || null,
        expiry_date: f.expiry || null,
        renewal_due_on: f.renewal || null,
        renewal_reminder_days: f.reminder ? Number(f.reminder) : null,
        description: t(f.description),
        conditions_text: t(f.conditions),
      }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog title="Add document" submitLabel="Record document" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        This records the document’s details. A file is optional and can be attached afterwards. Do not enter personal
        identity numbers.
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to add documents." />
      <FormField label="Category">
        {(props) => (
          <Select {...props} value={f.category} onChange={set("category")}>
            {options.categories.map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
          </Select>
        )}
      </FormField>
      {f.category === "CUSTOM" && (
        <FormField label="Category name" error={errors.label}>
          {(props) => <Input {...props} maxLength={80} value={f.label} onChange={set("label")} />}
        </FormField>
      )}
      <FormField label="Title" error={errors.title}>
        {(props) => <Input {...props} maxLength={200} value={f.title} onChange={set("title")} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Reference number" optional>
          {(props) => <Input {...props} maxLength={120} value={f.reference} onChange={set("reference")} />}
        </FormField>
        <FormField label="Issuing authority" optional>
          {(props) => <Input {...props} maxLength={200} value={f.authority} onChange={set("authority")} />}
        </FormField>
        <FormField label="Issue date" optional>
          {(props) => <Input {...props} type="date" value={f.issue} onChange={set("issue")} />}
        </FormField>
        <FormField label="Effective from" optional>
          {(props) => <Input {...props} type="date" value={f.effective} onChange={set("effective")} />}
        </FormField>
        <FormField label="Expiry date" optional error={errors.expiry}>
          {(props) => <Input {...props} type="date" value={f.expiry} onChange={set("expiry")} />}
        </FormField>
        <FormField label="Renewal due on" optional>
          {(props) => <Input {...props} type="date" value={f.renewal} onChange={set("renewal")} />}
        </FormField>
        <FormField label="Renewal reminder (days before)" optional error={errors.reminder} hint="Marks it as upcoming; no message is sent.">
          {(props) => <Input {...props} inputMode="numeric" value={f.reminder} onChange={set("reminder")} />}
        </FormField>
      </div>
      <FormField label="Description" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.description} onChange={set("description")} />}
      </FormField>
      <FormField label="Conditions" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.conditions} onChange={set("conditions")} />}
      </FormField>
    </FormDialog>
  );
}
