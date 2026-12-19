"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { saveFile } from "@/components/trusts/document-common";
import { dayLabel, humanize } from "@/components/trusts/legal-common";
import {
  Badge,
  Button,
  DataTable,
  DetailList,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  Textarea,
  linkClass,
} from "@/design-system";
import { downloadSchoolDocument, linkAffiliationDocument, listAffiliationDocuments, listSchoolDocuments, removeAffiliationDocument } from "@/lib/api/school-documents";
import {
  activateAffiliation,
  createAffiliation,
  listAffiliations,
  renewAffiliation,
  retireAffiliation,
  verifyAffiliation,
  type Affiliation,
} from "@/lib/api/school-regulatory";
import { formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import {
  ComplianceFrame,
  NOT_GOVERNMENT,
  RetireDialog,
  span,
  useSchoolCompliance,
  verificationLabel,
  verifiedOn,
  VerifyDialog,
} from "./compliance-common";
import { EvidencePicker } from "./evidence-picker";
import { DocumentName } from "./document-link";
import { RemoveEvidenceDialog } from "./remove-evidence-dialog";

const STATE: Record<string, { label: string; tone: "green" | "grey" | "amber" | "red" | "blue" }> = {
  DRAFT: { label: "Draft", tone: "amber" },
  ACTIVE: { label: "Current", tone: "green" },
  FUTURE: { label: "Upcoming", tone: "blue" },
  EXPIRED: { label: "Expired", tone: "red" },
  RENEWED: { label: "Renewed", tone: "grey" },
  RETIRED: { label: "Retired", tone: "grey" },
};

const stateOf = (row: Affiliation) => row.effective_status ?? row.status;
const stateLabel = (row: Affiliation) => STATE[stateOf(row)]?.label ?? humanize(stateOf(row));
const kindLabel = (kind: string) => (kind === "RECOGNITION" ? "Recognition" : "Affiliation");

function StateBadge({ row }: { row: Affiliation }) {
  return <Badge tone={STATE[stateOf(row)]?.tone ?? "grey"}>{stateLabel(row)}</Badge>;
}

const GROUPS: { title: string; states: string[] }[] = [
  { title: "Current and upcoming", states: ["ACTIVE", "FUTURE"] },
  { title: "Drafts awaiting activation", states: ["DRAFT"] },
  { title: "History", states: ["EXPIRED", "RENEWED", "RETIRED"] },
];

export function Affiliations() {
  const { orgId, schoolId } = useSchoolCompliance();
  return (
    <ComplianceFrame>
      {/* Keyed so that nothing loaded or selected for one School survives a switch. */}
      <Register key={`${orgId}-${schoolId}`} />
    </ComplianceFrame>
  );
}

function Register() {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const list = useResource(() => listAffiliations(orgId, schoolId), `affiliations-${orgId}-${schoolId}`);
  const [selected, setSelected] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const canManage = can("school_regulatory.manage");

  async function changed(message: string, open?: number) {
    setNotice(message);
    await list.reload();
    if (open !== undefined) setSelected(open);
  }

  return (
    <Section
      title="Affiliations and recognition"
      actions={
        canManage && selected === null ? (
          <Button variant="primary" onClick={() => { setNotice(null); setAdding(true); }}>
            Add record
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-4">
        {notice && <Notice tone="success">{notice}</Notice>}
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading affiliations">
          {({ items }) => {
            const row = items.find((item) => item.id === selected);
            if (row) {
              return (
                <AffiliationDetail
                  key={row.id}
                  row={row}
                  rows={items}
                  onBack={() => { setNotice(null); setSelected(null); }}
                  onOpen={(id) => { setNotice(null); setSelected(id); }}
                  onChanged={changed}
                />
              );
            }
            return (
              <div className="space-y-4">
                <Notice>
                  Record affiliation with a board and recognition by an authority here. An academic board chosen in Academic
                  Setup establishes neither, and one record never implies another. {NOT_GOVERNMENT}
                </Notice>
                {items.length === 0 && (
                  <EmptyState title="No affiliation or recognition records">
                    {canManage ? "Add each affiliation and recognition the School holds." : "None have been recorded for this School."}
                  </EmptyState>
                )}
                {GROUPS.map((group) => {
                  const rows = items.filter((item) => group.states.includes(stateOf(item)));
                  return rows.length === 0 ? null : (
                    <Section key={group.title} title={group.title}>
                      <DataTable
                        label={group.title}
                        rows={rows}
                        rowKey={(r) => r.id}
                        columns={[
                          {
                            header: "Authority",
                            cell: (r) => (
                              <span className="text-left">
                                <span className="font-medium text-heading">{r.authority_name}</span>
                                <span className="block text-xs text-secondary">
                                  {kindLabel(r.record_kind)} · {r.affiliation_number}
                                </span>
                              </span>
                            ),
                          },
                          { header: "Validity", cell: (r) => span(r.effective_from, r.valid_until) },
                          { header: "State", cell: (r) => <StateBadge row={r} /> },
                          { header: "Verification", cell: (r) => verificationLabel(r.verification_status) },
                          {
                            header: "Actions",
                            align: "right",
                            cell: (r) => (
                              <Button
                                onClick={() => { setNotice(null); setSelected(r.id); }}
                                aria-label={`View ${kindLabel(r.record_kind)} ${r.affiliation_number} from ${dayLabel(r.effective_from)}`}
                              >
                                View
                              </Button>
                            ),
                          },
                        ]}
                      />
                    </Section>
                  );
                })}
              </div>
            );
          }}
        </ResourceView>
      </div>
      {adding && (
        <RecordDialog
          onClose={() => setAdding(false)}
          onDone={(created) => {
            setAdding(false);
            void changed("Record saved as a draft. Activate it once it is in force.", created.id);
          }}
        />
      )}
    </Section>
  );
}

type Dialog = "activate" | "renew" | "verify" | "retire" | "evidence" | null;

function AffiliationDetail({
  row,
  rows,
  onBack,
  onOpen,
  onChanged,
}: {
  row: Affiliation;
  rows: Affiliation[];
  onBack: () => void;
  onOpen: (id: number) => void;
  onChanged: (message: string, open?: number) => Promise<void>;
}) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [evidenceRound, setEvidenceRound] = useState(0);
  const manage = can("school_regulatory.manage");
  const state = stateOf(row);
  // A withdrawn (retired) renewal draft does not stand in the way of a new one.
  const successor = rows.find((item) => item.id === row.superseded_by_id && item.status !== "RETIRED");
  const predecessor = rows.find((item) => item.superseded_by_id === row.id);
  const historical = state === "RETIRED" || state === "RENEWED";
  const lapsed = row.valid_until !== null && row.valid_until < todayAtInstitution();

  // What the server accepts in this state; it decides again when asked.
  const offer = {
    activate: manage && row.status === "DRAFT",
    renew: manage && !historical && (row.status === "ACTIVE" || row.status === "EXPIRED") && !successor,
    verify: can("school_regulatory.verify") && (row.status === "DRAFT" || row.status === "ACTIVE") && !historical && !lapsed,
    retire: manage && !historical,
    attach: manage && can("document.view") && !historical,
  };

  const close = () => setDialog(null);
  const open = (next: Dialog) => () => setDialog(next);
  async function done(message: string, next?: number) {
    setDialog(null);
    await onChanged(message, next);
  }
  const stale = () => void done("Reloaded the latest records.");

  return (
    <div className="space-y-5">
      <Button onClick={onBack}>Back to affiliations and recognition</Button>
      <Section
        title={`${kindLabel(row.record_kind)}: ${row.authority_name}`}
        actions={
          <>
            {offer.activate && <Button variant="primary" onClick={open("activate")}>Activate</Button>}
            {offer.renew && <Button onClick={open("renew")}>Renew</Button>}
            {offer.verify && <Button onClick={open("verify")}>Verify</Button>}
            {offer.retire && <Button onClick={open("retire")}>Retire</Button>}
          </>
        }
      >
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Record states">
            <StateBadge row={row} />
            <Badge tone="grey">{`Verification: ${verificationLabel(row.verification_status)}`}</Badge>
          </div>
          <p className="text-xs text-secondary">{NOT_GOVERNMENT}</p>
          {historical && <Notice>This record is historical and read-only.</Notice>}
          {state === "DRAFT" && <Notice>A draft is not in force until it is activated.</Notice>}
          <DetailList
            items={[
              ["Record type", kindLabel(row.record_kind)],
              ["Affiliation or recognition number", row.affiliation_number],
              ["Category", row.category],
              ["Applicable levels", row.applicable_levels_json?.join(", ")],
              ["Effective from", dayLabel(row.effective_from)],
              ["Valid until", row.valid_until ? dayLabel(row.valid_until) : "Open-ended"],
              ["Renewal due", dayLabel(row.renewal_due_on)],
              ["Conditions", row.conditions_text],
              ["Verification recorded on", verifiedOn(row.verified_at)],
              ["Reason for the latest change", row.change_reason],
              ...(row.supporting_doc_ref ? [["Older text reference (not evidence)", row.supporting_doc_ref] as [string, string]] : []),
            ]}
          />
          {(predecessor || successor) && (
            <div className="flex flex-wrap gap-2">
              {predecessor && (
                <Button onClick={() => onOpen(predecessor.id)}>
                  Open the earlier term ({dayLabel(predecessor.effective_from)})
                </Button>
              )}
              {successor && (
                <Button onClick={() => onOpen(successor.id)}>
                  Open the renewal ({dayLabel(successor.effective_from)}, {stateLabel(successor).toLowerCase()})
                </Button>
              )}
            </div>
          )}
        </div>
      </Section>

      <Evidence
        key={evidenceRound}
        affiliationId={row.id}
        onAttach={offer.attach ? open("evidence") : undefined}
        canRemove={offer.attach}
        onRemoved={() => setEvidenceRound((n) => n + 1)}
      />

      {dialog === "activate" && (
        <ConfirmDialog
          title="Activate record"
          confirmLabel="Activate"
          forbidden="You don’t have permission to activate records."
          action={() => activateAffiliation(orgId, schoolId, row.id, { expected_row_version: row.row_version })}
          onDone={() => void done("Record activated.")}
          onClose={close}
          onConflict={() => void onChanged("Reloaded the latest records.")}
        >
          <p>
            {row.authority_name} {row.affiliation_number} takes effect from {dayLabel(row.effective_from)}. A record being
            renewed stays on record.
          </p>
        </ConfirmDialog>
      )}
      {dialog === "renew" && (
        <RecordDialog
          renewing={row}
          onClose={close}
          onDone={(created) => void done("Renewal saved as a draft. Activate it to bring it into force.", created.id)}
          onStale={stale}
        />
      )}
      {dialog === "verify" && (
        <VerifyDialog
          title={`Verify ${kindLabel(row.record_kind).toLowerCase()}`}
          current={row.verification_status}
          withNotes={false}
          action={(verification_status) =>
            verifyAffiliation(orgId, schoolId, row.id, { expected_row_version: row.row_version, verification_status })
          }
          onClose={close}
          onDone={() => void done("Verification recorded.")}
          onStale={stale}
        />
      )}
      {dialog === "retire" && (
        <RetireDialog
          title="Retire record"
          intro="Retiring ends the use of this record. It is kept, with its evidence, and cannot be deleted."
          action={(change_reason) =>
            retireAffiliation(orgId, schoolId, row.id, { expected_row_version: row.row_version, change_reason })
          }
          onClose={close}
          onDone={() => void done("Record retired. Its history is kept.")}
          onStale={stale}
        />
      )}
      {dialog === "evidence" && (
        <EvidencePicker
          attach={(choice) => linkAffiliationDocument(orgId, schoolId, row.id, choice)}
          onClose={close}
          onDone={() => {
            setDialog(null);
            setEvidenceRound((n) => n + 1);
          }}
        />
      )}
    </div>
  );
}

function Evidence({
  affiliationId,
  onAttach,
  canRemove,
  onRemoved,
}: {
  affiliationId: number;
  onAttach?: () => void;
  canRemove: boolean;
  onRemoved: () => void;
}) {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const viewDocuments = can("document.view");
  const [removing, setRemoving] = useState<number | null>(null);
  const [history, setHistory] = useState(false);
  const links = useResource(
    () => listAffiliationDocuments(orgId, schoolId, affiliationId, history),
    `evidence-${orgId}-${schoolId}-${affiliationId}-${history}`,
  );
  // Titles only for someone who may see the register; otherwise the document number.
  const titles = useResource(
    async () => (viewDocuments ? listSchoolDocuments(orgId, schoolId) : { ok: true as const, data: { items: [] } }),
    `evidence-titles-${orgId}-${schoolId}-${viewDocuments}`,
  );
  const download = useAction();
  const known = new Map((titles.resource.state === "ready" ? titles.resource.data.items : []).map((i) => [i.document.id, i.document]));
  const titleOf = (documentId: number, title?: string | null) => title ?? known.get(documentId)?.title ?? `Document ${documentId}`;

  async function fetchFile(documentId: number, versionId: number | undefined) {
    const result = await download.run(() => downloadSchoolDocument(orgId, schoolId, documentId, versionId));
    if (result?.ok) saveFile(result.data.blob, result.data.filename);
  }

  return (
    <Section title="Supporting evidence" actions={onAttach ? <Button onClick={onAttach}>Attach evidence</Button> : undefined}>
      <div className="space-y-3">
        <ActionError failure={download.failure} forbidden="You do not have permission to download this file." />
        <Button onClick={() => setHistory((v) => !v)}>{history ? "Hide removed evidence" : "Show removed evidence"}</Button>
        <ResourceView resource={links.resource} onRetry={links.retry} label="Loading evidence">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState title="No evidence attached">
                Attach the certificate or order from the School’s compliance documents.
              </EmptyState>
            ) : (
              <DataTable
                label="Supporting evidence"
                rows={items}
                rowKey={(l) => l.id}
                columns={[
                  {
                    header: "Document",
                    cell: (l) => (
                      <DocumentName
                        orgId={orgId}
                        schoolId={schoolId}
                        documentId={l.document_id}
                        title={viewDocuments ? (l.document_title ?? known.get(l.document_id)?.title) : null}
                      />
                    ),
                  },
                  {
                    header: "Version",
                    cell: (l) => {
                      const doc = known.get(l.document_id);
                      if (!doc) return "Attached version";
                      return l.document_version_id === null || doc.current_version_id === l.document_version_id ? "Current version" : "An earlier version";
                    },
                  },
                  { header: "Role", cell: (l) => humanize(l.link_role) },
                  { header: "Attached", nowrap: true, cell: (l) => formatDate(l.created_at) },
                  ...(history
                    ? [
                        {
                          header: "Removed",
                          cell: (l: (typeof items)[number]) =>
                            l.removed_at
                              ? `${formatDate(l.removed_at)} by ${l.removed_by_name ?? "a name not recorded"}: ${l.removal_reason}`
                              : "Still attached",
                        },
                      ]
                    : []),
                  {
                    header: "Actions",
                    align: "right",
                    cell: (l) => (
                      <span className="flex flex-wrap items-center justify-end gap-2">
                        {can("document.download") ? (
                          <Button
                            disabled={download.pending}
                            aria-label={`Download ${titleOf(l.document_id, l.document_title)}`}
                            onClick={() => void fetchFile(l.document_id, l.document_version_id ?? undefined)}
                          >
                            Download
                          </Button>
                        ) : (
                          <span className="text-xs text-secondary">Download not permitted</span>
                        )}
                        {canRemove && !l.removed_at && (
                          <Button aria-label={`Remove ${titleOf(l.document_id, l.document_title)}`} onClick={() => setRemoving(l.id)}>
                            Remove
                          </Button>
                        )}
                      </span>
                    ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
        <p className="text-xs text-secondary">
          Removing evidence keeps its history.{" "}
          {viewDocuments && (
            <Link className={linkClass} href={`/trusts/${orgId}/schools/${schoolId}/documents`}>
              Open compliance documents
            </Link>
          )}
        </p>
      </div>
      {removing !== null && (
        <RemoveEvidenceDialog
          action={(reason) => removeAffiliationDocument(orgId, schoolId, affiliationId, removing, { reason })}
          onClose={() => setRemoving(null)}
          onDone={onRemoved}
          onStale={onRemoved}
        />
      )}
    </Section>
  );
}

/** A new record, or the next term of an existing one. Both are saved as drafts. */
function RecordDialog({
  renewing,
  onClose,
  onDone,
  onStale,
}: {
  renewing?: Affiliation;
  onClose: () => void;
  onDone: (created: Affiliation) => void;
  onStale?: () => void;
}) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [f, setF] = useState({
    kind: "AFFILIATION",
    authority: "",
    number: "",
    category: "",
    levels: "",
    from: "",
    until: "",
    due: "",
    conditions: "",
    reason: "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit() {
    const p: Record<string, string> = {};
    if (!renewing && !f.authority.trim()) p.authority = "Enter the authority.";
    if (!renewing && !f.number.trim()) p.number = "Enter the number it issued.";
    if (!f.from) p.from = "Enter the date it takes effect.";
    else if (renewing && f.from <= renewing.effective_from)
      p.from = `The renewal must start after ${dayLabel(renewing.effective_from)}.`;
    if (f.until && f.from && f.until < f.from) p.until = "The end date cannot be before the start date.";
    if (!f.reason.trim()) p.reason = "Say why this is being recorded.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const term = {
      effective_from: f.from,
      valid_until: f.until || null,
      renewal_due_on: f.due || null,
      conditions_text: f.conditions.trim() || null,
      change_reason: f.reason.trim(),
    };
    const levels = f.levels.split(",").map((level) => level.trim()).filter(Boolean);
    const result = await run(() =>
      renewing
        ? renewAffiliation(orgId, schoolId, renewing.id, { ...term, expected_row_version: renewing.row_version })
        : createAffiliation(orgId, schoolId, {
            ...term,
            record_kind: f.kind,
            authority_name: f.authority.trim(),
            affiliation_number: f.number.trim(),
            category: f.category.trim() || null,
            applicable_levels: levels.length ? levels : null,
          }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog
      title={renewing ? "Renew record" : "Add affiliation or recognition"}
      submitLabel="Save draft"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      {renewing ? (
        <p className="text-sm text-secondary">
          A new term for {renewing.authority_name} {renewing.affiliation_number}. The present record keeps its own dates.
          Leave conditions blank to carry them forward.
        </p>
      ) : (
        <>
          <FormField label="Record type">
            {(props) => (
              <Select {...props} value={f.kind} onChange={set("kind")}>
                <option value="AFFILIATION">Affiliation (with a board)</option>
                <option value="RECOGNITION">Recognition (by an authority)</option>
              </Select>
            )}
          </FormField>
          <FormField label="Authority" error={errors.authority}>
            {(props) => <Input {...props} maxLength={160} value={f.authority} onChange={set("authority")} />}
          </FormField>
          <FormField label="Affiliation or recognition number" error={errors.number}>
            {(props) => <Input {...props} maxLength={100} value={f.number} onChange={set("number")} />}
          </FormField>
          <FormField label="Category" optional>
            {(props) => <Input {...props} maxLength={80} value={f.category} onChange={set("category")} />}
          </FormField>
          <FormField label="Applicable levels" optional hint="Separate with commas, for example Primary, Secondary.">
            {(props) => <Input {...props} value={f.levels} onChange={set("levels")} />}
          </FormField>
        </>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Effective from" error={errors.from}>
          {(props) => <Input {...props} type="date" value={f.from} onChange={set("from")} />}
        </FormField>
        <FormField label="Valid until" optional error={errors.until}>
          {(props) => <Input {...props} type="date" value={f.until} onChange={set("until")} />}
        </FormField>
        <FormField label="Renewal due on" optional>
          {(props) => <Input {...props} type="date" value={f.due} onChange={set("due")} />}
        </FormField>
      </div>
      <FormField label="Conditions" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={1000} value={f.conditions} onChange={set("conditions")} />}
      </FormField>
      <FormField label="Reason for recording" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.reason} onChange={set("reason")} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage these records." onReload={onStale} />
    </FormDialog>
  );
}
