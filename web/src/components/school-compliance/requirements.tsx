"use client";

/**
 * Compliance document requirements (SCH-029): the School's status against what applies to it,
 * and the definitions of the Trust or of one School. Status is always the server's answer.
 */

import Link from "next/link";
import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { dayLabel, humanize } from "@/components/trusts/legal-common";
import { useTrust } from "@/components/trusts/trust-shell";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, linkClass, Notice, Section, Select, Textarea, type BadgeTone } from "@/design-system";
import {
  activateRequirement,
  addRequirementEvidence,
  createRequirement,
  getSchoolCompliance,
  listRequirementEvidence,
  listRequirements,
  removeRequirementEvidence,
  retireRequirement,
  supersedeRequirement,
  type ComplianceItem,
  type Requirement,
} from "@/lib/api/compliance-requirements";
import { listSchoolDocuments, SCHOOL_DOCUMENT_CATEGORIES } from "@/lib/api/school-documents";
import { formatDate } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { ComplianceFrame, RetireDialog, useSchoolCompliance, verificationLabel } from "./compliance-common";
import { DocumentName } from "./document-link";
import { documentCategory } from "./document-rules";
import { RemoveEvidenceDialog } from "./remove-evidence-dialog";

const STATES: Record<string, { label: string; tone: BadgeTone }> = {
  SATISFIED: { label: "Present and valid", tone: "green" },
  ATTENTION_REQUIRED: { label: "Renewal or expiry approaching", tone: "amber" },
  UNVERIFIED: { label: "Awaiting verification", tone: "amber" },
  EXPIRED: { label: "Expired", tone: "red" },
  MISSING: { label: "Missing", tone: "red" },
  NOT_APPLICABLE: { label: "Not applicable", tone: "grey" },
};
const DESIGNATIONS: Record<string, string> = {
  MANDATORY: "Mandatory",
  RECOMMENDED: "Recommended",
  NOT_APPLICABLE: "Not applicable to this School",
};
const LIFECYCLE: Record<string, string> = {
  DRAFT: "Draft",
  SCHEDULED: "Scheduled",
  IN_FORCE: "In force",
  ENDED: "Ended",
  RETIRED: "Retired",
};
const OPEN_STATES = ["MISSING", "EXPIRED", "ATTENTION_REQUIRED", "UNVERIFIED"];

export function SchoolRequirements() {
  const { orgId, schoolId } = useSchoolCompliance();
  return (
    <ComplianceFrame>
      {/* Keyed so that nothing loaded or selected for one School survives a switch. */}
      <SchoolView key={`${orgId}-${schoolId}`} />
    </ComplianceFrame>
  );
}

export function TrustRequirements() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  return (
    <Definitions
      key={trust.id}
      orgId={trust.id}
      schoolId={null}
      canManage={can("document_requirement.manage")}
      onChanged={() => {}}
    />
  );
}

function SchoolView() {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [selected, setSelected] = useState<number | null>(null);
  const [openOnly, setOpenOnly] = useState(false);
  const status = useResource(() => getSchoolCompliance(orgId, schoolId), `compliance-${orgId}-${schoolId}`);

  return (
    <div className="space-y-5">
      <Section title="Required documents">
        <div className="space-y-4">
          <Notice>
            Only a document linked to a requirement counts towards it. This is the institution’s own check, not a
            government certification, and no reminder is sent.
          </Notice>
          <ResourceView resource={status.resource} onRetry={status.retry} label="Loading requirement status">
            {({ evaluated_on, items }) => {
              const chosen = items.find((i) => i.requirement.id === selected);
              if (chosen) {
                return (
                  <ItemDetail
                    item={chosen}
                    onBack={() => setSelected(null)}
                    onChanged={() => void status.reload()}
                  />
                );
              }
              const rows = openOnly ? items.filter((i) => OPEN_STATES.includes(i.state)) : items;
              return (
                <div className="space-y-3">
                  <p className="text-sm text-secondary">
                    {`As of ${dayLabel(evaluated_on)}: ${items.filter((i) => OPEN_STATES.includes(i.state)).length} of ${items.length} need attention.`}
                  </p>
                  <Checkbox checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)}>
                    Show only those needing attention
                  </Checkbox>
                  {rows.length === 0 ? (
                    <EmptyState title={items.length ? "Nothing needs attention" : "No requirements apply"}>
                      {items.length ? "Every applicable requirement is met." : "No document requirement is in force for this School."}
                    </EmptyState>
                  ) : (
                    <DataTable
                      label="Required documents"
                      rows={rows}
                      rowKey={(i) => i.requirement.id}
                      columns={[
                        {
                          header: "Requirement",
                          cell: ({ requirement: r }) => (
                            <span className="text-left">
                              <span className="font-medium text-heading">{r.name}</span>
                              <span className="block text-xs text-secondary">
                                {documentCategory(r.category)} · {r.school_id === null ? "Set by the Trust" : "Set by this School"}
                              </span>
                            </span>
                          ),
                        },
                        { header: "Level", cell: (i) => DESIGNATIONS[i.requirement.designation] },
                        { header: "Status", cell: (i) => <StateBadge state={i.state} /> },
                        {
                          header: "Actions",
                          align: "right",
                          cell: (i) => (
                            <Button aria-label={`Open ${i.requirement.name}`} onClick={() => setSelected(i.requirement.id)}>
                              Open
                            </Button>
                          ),
                        },
                      ]}
                    />
                  )}
                </div>
              );
            }}
          </ResourceView>
        </div>
      </Section>
      {selected === null && (
        <Definitions
          orgId={orgId}
          schoolId={schoolId}
          canManage={can("document_requirement.manage")}
          onChanged={() => void status.reload()}
        />
      )}
    </div>
  );
}

function StateBadge({ state }: { state: string }) {
  const known = STATES[state];
  return <Badge tone={known?.tone ?? "grey"}>{known?.label ?? humanize(state)}</Badge>;
}

function ItemDetail({ item, onBack, onChanged }: { item: ComplianceItem; onBack: () => void; onChanged: () => void }) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const r = item.requirement;
  const manage = can("document.manage");
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<number | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [round, setRound] = useState(0);

  function changed() {
    setAdding(false);
    setRemoving(null);
    setRound((n) => n + 1);
    onChanged();
  }

  return (
    <div className="space-y-3">
      <Button onClick={onBack}>Back to required documents</Button>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold text-heading">{r.name}</h3>
        <StateBadge state={item.state} />
        <Badge tone="grey">{DESIGNATIONS[r.designation]}</Badge>
      </div>
      {r.description && <p className="text-sm text-secondary">{r.description}</p>}
      <p className="text-sm text-secondary">
        {documentCategory(r.category)}
        {r.verification_required ? " · The institution must verify the document." : ""}
      </p>
      {item.overrides_trust && <Notice>This School’s definition replaces the Trust’s recommendation.</Notice>}
      {item.evidence.length === 0 ? (
        <EmptyState title="No document linked">
          Link a {documentCategory(r.category).toLowerCase()} document from this School’s register.
        </EmptyState>
      ) : (
        <DataTable
          label="Linked documents"
          rows={item.evidence}
          rowKey={(e) => e.link_id}
          columns={[
            {
              header: "Document",
              cell: (e) => <DocumentName orgId={orgId} schoolId={schoolId} documentId={e.document_id} title={e.title} />,
            },
            {
              header: "Counts as",
              cell: (e) => (e.state ? <StateBadge state={e.state} /> : <span className="text-sm">{e.ineligible_reason}</span>),
            },
            { header: "Verification", cell: (e) => verificationLabel(e.verification_status) },
            { header: "Valid until", cell: (e) => (e.expiry_date ? dayLabel(e.expiry_date) : "No expiry date") },
            {
              header: "Actions",
              align: "right",
              cell: (e) =>
                manage ? (
                  <Button aria-label={`Remove ${e.title}`} onClick={() => setRemoving(e.link_id)}>
                    Remove
                  </Button>
                ) : null,
            },
          ]}
        />
      )}
      <div className="flex flex-wrap items-center gap-3">
        {manage && item.state !== "NOT_APPLICABLE" && <Button onClick={() => setAdding(true)}>Link a document</Button>}
        <Button onClick={() => setShowHistory((v) => !v)}>{showHistory ? "Hide history" : "Show history"}</Button>
        <Link className={linkClass} href={`/trusts/${orgId}/schools/${schoolId}/documents`}>
          Open compliance documents
        </Link>
      </div>
      {showHistory && <History key={round} requirementId={r.id} />}
      {adding && <LinkDialog requirement={r} onClose={() => setAdding(false)} onDone={changed} />}
      {removing !== null && (
        <RemoveEvidenceDialog
          action={(reason) => removeRequirementEvidence(orgId, schoolId, removing, { reason })}
          onClose={() => setRemoving(null)}
          onDone={changed}
          onStale={changed}
        />
      )}
    </div>
  );
}

function History({ requirementId }: { requirementId: number }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const history = useResource(
    () => listRequirementEvidence(orgId, schoolId, requirementId),
    `requirement-history-${orgId}-${schoolId}-${requirementId}`,
  );
  return (
    <ResourceView resource={history.resource} onRetry={history.retry} label="Loading history">
      {({ items }) =>
        items.length === 0 ? (
          <p className="text-sm text-secondary">No document has ever been linked.</p>
        ) : (
          <DataTable
            label="Link history"
            rows={items}
            rowKey={(l) => l.id}
            columns={[
              {
                header: "Document",
                cell: (l) => <DocumentName orgId={orgId} schoolId={schoolId} documentId={l.document_id} title={l.document_title} />,
              },
              { header: "Linked", cell: (l) => formatDate(l.created_at) },
              { header: "Removed", cell: (l) => (l.removed_at ? formatDate(l.removed_at) : "Still linked") },
              { header: "Removed by", cell: (l) => (l.removed_at ? (l.removed_by_name ?? "Name not recorded") : "") },
              { header: "Reason for removal", cell: (l) => l.removal_reason ?? "" },
            ]}
          />
        )
      }
    </ResourceView>
  );
}

function LinkDialog({ requirement, onClose, onDone }: { requirement: Requirement; onClose: () => void; onDone: () => void }) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [documentId, setDocumentId] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();
  const documents = useResource(
    () => listSchoolDocuments(orgId, schoolId, { category: requirement.category, status: "ACTIVE" }),
    `requirement-documents-${orgId}-${schoolId}-${requirement.category}`,
  );
  const items = documents.resource.state === "ready" ? documents.resource.data.items : [];

  async function submit() {
    if (!documentId) return setError("Choose a document.");
    setError(undefined);
    const result = await run(() => addRequirementEvidence(orgId, schoolId, requirement.id, { document_id: Number(documentId) }));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Link a document" submitLabel="Link to requirement" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Only this School’s active {documentCategory(requirement.category).toLowerCase()} documents can count towards it.
      </p>
      <FormField label="Document" error={error}>
        {(props) => (
          <Select {...props} value={documentId} onChange={(e) => setDocumentId(e.target.value)}>
            <option value="">{documents.resource.state === "loading" ? "Loading…" : "Choose a document"}</option>
            {items.map(({ document: d }) => (
              <option key={d.id} value={d.id}>{d.title}</option>
            ))}
          </Select>
        )}
      </FormField>
      {documents.resource.state === "ready" && items.length === 0 && (
        <Notice>There is no active document in this category. Add one under Compliance documents first.</Notice>
      )}
      <ActionError failure={failure} forbidden="You don’t have permission to link documents." />
    </FormDialog>
  );
}

type Dialog = { kind: "new" } | { kind: "supersede" | "activate" | "retire"; row: Requirement } | null;

function Definitions({
  orgId,
  schoolId,
  canManage,
  onChanged,
}: {
  orgId: number;
  schoolId: number | null;
  canManage: boolean;
  onChanged: () => void;
}) {
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const list = useResource(() => listRequirements(orgId, schoolId), `requirements-${orgId}-${schoolId}`);
  const own = (r: Requirement) => r.school_id === schoolId;

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await list.reload();
    onChanged();
  }
  const stale = () => void done("Reloaded the latest definitions.");

  return (
    <Section
      title={schoolId === null ? "Trust document requirements" : "Requirement definitions"}
      actions={canManage ? <Button onClick={() => { setNotice(null); setDialog({ kind: "new" }); }}>Add requirement</Button> : undefined}
    >
      <div className="space-y-3">
        <p className="text-sm text-secondary">
          {schoolId === null
            ? "These apply to every School. A School can change only those you mark as recommended."
            : "A School may add its own requirements and change the Trust’s recommendations, never its mandatory ones."}
        </p>
        {notice && <Notice tone="success">{notice}</Notice>}
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading definitions">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState title="No requirements defined">
                {canManage ? "Add the documents a School is expected to hold." : "Nothing has been defined."}
              </EmptyState>
            ) : (
              <DataTable
                label="Requirement definitions"
                rows={items}
                rowKey={(r) => r.id}
                columns={[
                  {
                    header: "Requirement",
                    cell: (r) => (
                      <span className="text-left">
                        <span className="font-medium text-heading">{r.name}</span>
                        <span className="block text-xs text-secondary">
                          {r.requirement_code} · {documentCategory(r.category)}
                          {schoolId !== null && r.school_id === null ? " · Trust" : ""}
                        </span>
                      </span>
                    ),
                  },
                  { header: "Level", cell: (r) => DESIGNATIONS[r.designation] },
                  {
                    header: "Period",
                    cell: (r) => `${dayLabel(r.effective_from)} – ${r.effective_to ? dayLabel(r.effective_to) : "open"}`,
                  },
                  { header: "State", cell: (r) => <Badge tone={r.state === "IN_FORCE" ? "green" : "grey"}>{LIFECYCLE[r.state ?? r.status]}</Badge> },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (r) =>
                      canManage && own(r) && r.status !== "RETIRED" ? (
                        <span className="flex flex-wrap justify-end gap-2">
                          {r.status === "DRAFT" && (
                            <Button aria-label={`Activate ${r.name}`} onClick={() => setDialog({ kind: "activate", row: r })}>Activate</Button>
                          )}
                          {r.status === "ACTIVE" && (
                            <Button aria-label={`Change ${r.name}`} onClick={() => setDialog({ kind: "supersede", row: r })}>Change</Button>
                          )}
                          <Button aria-label={`Retire ${r.name}`} onClick={() => setDialog({ kind: "retire", row: r })}>Retire</Button>
                        </span>
                      ) : null,
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </div>
      {(dialog?.kind === "new" || dialog?.kind === "supersede") && (
        <RequirementDialog
          orgId={orgId}
          schoolId={schoolId}
          replacing={dialog.kind === "supersede" ? dialog.row : undefined}
          onClose={() => setDialog(null)}
          onDone={() => void done("Saved as a draft. Activate it to apply it.")}
          onStale={stale}
        />
      )}
      {dialog?.kind === "activate" && (
        <ConfirmDialog
          title="Activate requirement"
          confirmLabel="Activate"
          forbidden="You don’t have permission to activate requirements."
          action={() => activateRequirement(orgId, schoolId, dialog.row.id, { expected_row_version: dialog.row.row_version })}
          onDone={() => void done("Requirement activated.")}
          onClose={() => setDialog(null)}
          onConflict={() => void list.reload()}
        >
          <p>
            {dialog.row.name} applies from {dayLabel(dialog.row.effective_from)}.
            {dialog.row.supersedes_id ? " The present definition ends the day before." : ""}
          </p>
        </ConfirmDialog>
      )}
      {dialog?.kind === "retire" && (
        <RetireDialog
          title="Retire requirement"
          intro="It stops applying at once. The definition and its document history are kept."
          action={(change_reason) =>
            retireRequirement(orgId, schoolId, dialog.row.id, { expected_row_version: dialog.row.row_version, change_reason })
          }
          onClose={() => setDialog(null)}
          onDone={() => void done("Requirement retired.")}
          onStale={stale}
        />
      )}
    </Section>
  );
}

function RequirementDialog({
  orgId,
  schoolId,
  replacing,
  onClose,
  onDone,
  onStale,
}: {
  orgId: number;
  schoolId: number | null;
  replacing?: Requirement;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const [f, setF] = useState({
    code: replacing?.requirement_code ?? "",
    name: replacing?.name ?? "",
    description: replacing?.description ?? "",
    category: replacing?.category ?? SCHOOL_DOCUMENT_CATEGORIES[0],
    designation: replacing?.designation ?? "MANDATORY",
    from: "",
    to: "",
    reason: "",
  });
  const [verify, setVerify] = useState(replacing?.verification_required ?? false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit() {
    const p: Record<string, string> = {};
    if (!/^[A-Za-z0-9][A-Za-z0-9_]{1,39}$/.test(f.code.trim())) p.code = "Use 2 to 40 letters, digits or underscores.";
    if (!f.name.trim()) p.name = "Enter a name.";
    if (!f.from) p.from = "Choose when it starts to apply.";
    else if (replacing && f.from <= replacing.effective_from) p.from = "It must start after the present definition.";
    if (f.to && f.from && f.to < f.from) p.to = "The end cannot be before the start.";
    if (!f.reason.trim()) p.reason = "Say why.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const body = {
      name: f.name.trim(),
      description: f.description.trim() || undefined,
      category: f.category,
      designation: f.designation,
      verification_required: verify,
      effective_from: f.from,
      effective_to: f.to || undefined,
      change_reason: f.reason.trim(),
    };
    const result = await run(() =>
      replacing
        ? supersedeRequirement(orgId, schoolId, replacing.id, body)
        : createRequirement(orgId, schoolId, { ...body, requirement_code: f.code.trim() }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog
      title={replacing ? "Change requirement" : "Add requirement"}
      submitLabel="Save draft"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <ActionError failure={failure} forbidden="You don’t have permission to define requirements." onReload={onStale} />
      <FormField label="Code" error={errors.code} hint="A School definition with a Trust code refers to the same requirement.">
        {(props) => <Input {...props} maxLength={40} value={f.code} disabled={!!replacing} onChange={set("code")} />}
      </FormField>
      <FormField label="Name" error={errors.name}>
        {(props) => <Input {...props} maxLength={160} value={f.name} onChange={set("name")} />}
      </FormField>
      <FormField label="Description" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.description} onChange={set("description")} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Document category">
          {(props) => (
            <Select {...props} value={f.category} onChange={set("category")}>
              {SCHOOL_DOCUMENT_CATEGORIES.map((c) => (
                <option key={c} value={c}>{documentCategory(c)}</option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="Level">
          {(props) => (
            <Select {...props} value={f.designation} onChange={set("designation")}>
              <option value="MANDATORY">Mandatory</option>
              <option value="RECOMMENDED">Recommended</option>
              {schoolId !== null && <option value="NOT_APPLICABLE">Not applicable to this School</option>}
            </Select>
          )}
        </FormField>
        <FormField label="Applies from" error={errors.from}>
          {(props) => <Input {...props} type="date" value={f.from} onChange={set("from")} />}
        </FormField>
        <FormField label="Applies until" optional error={errors.to}>
          {(props) => <Input {...props} type="date" value={f.to} onChange={set("to")} />}
        </FormField>
      </div>
      <Checkbox checked={verify} onChange={(e) => setVerify(e.target.checked)}>
        The document must be verified by the institution
      </Checkbox>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.reason} onChange={set("reason")} />}
      </FormField>
    </FormDialog>
  );
}
