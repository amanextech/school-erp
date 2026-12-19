"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { dayLabel, humanize, IDENTIFIER_LABELS } from "@/components/trusts/legal-common";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select, Textarea } from "@/design-system";
import {
  createSchoolIdentifier,
  listSchoolIdentifiers,
  retireSchoolIdentifier,
  verifySchoolIdentifier,
  type SchoolIdentifier,
} from "@/lib/api/school-regulatory";
import { todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { SensitivityField } from "@/components/trusts/sensitivity-field";
import { RetireDialog, span, useSchoolCompliance, verificationLabel, verifiedOn, VerifyDialog } from "./compliance-common";

/** The registration number of the Trust belongs to its legal profile, so it is not offered. */
const TYPES: Record<string, string> = {
  UDISE_PLUS: "UDISE+ code",
  BOARD_SCHOOL_CODE: "Board school code",
  AFFILIATION_NO: "Affiliation number",
  RECOGNITION_NO: "Recognition number",
  ...IDENTIFIER_LABELS,
};

const STATE_TONE: Record<string, "green" | "grey" | "amber" | "red" | "blue"> = {
  ACTIVE: "green",
  FUTURE: "blue",
  EXPIRED: "amber",
  HISTORICAL: "grey",
  RETIRED: "grey",
};

const typeLabel = (type: string) => TYPES[type] ?? humanize(type);
const OTHER = "OTHER_INSTITUTIONAL";

type Dialog = { kind: "add" } | { kind: "verify" | "retire"; row: SchoolIdentifier } | null;

export function SchoolIdentifiers() {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const [status, setStatus] = useState("");
  const { resource, reload, retry } = useResource(
    () => listSchoolIdentifiers(orgId, schoolId, status || undefined),
    `school-identifiers-${orgId}-${schoolId}-${status}`,
  );
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const canManage = can("school_regulatory.manage");
  const canVerify = can("school_regulatory.verify");
  const close = () => setDialog(null);

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await reload();
  }

  return (
    <div id="identifiers">
      <Section
        title="Regulatory identifiers"
        description="UDISE+, board and recognition identifiers issued to this School. They are not the internal school code."
        actions={
          canManage ? (
            <Button variant="primary" onClick={() => { setNotice(null); setDialog({ kind: "add" }); }}>
              Add identifier
            </Button>
          ) : undefined
        }
      >
        <div className="space-y-3">
          {notice && <Notice tone="success">{notice}</Notice>}
          <div className="max-w-xs">
            <FormField label="Show identifiers">
              {(props) => (
                <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
                  <option value="">All, including retired</option>
                  <option value="ACTIVE">Current</option>
                  <option value="FUTURE">Upcoming</option>
                  <option value="EXPIRED">Expired</option>
                  <option value="RETIRED">Retired</option>
                </Select>
              )}
            </FormField>
          </div>
          <ResourceView resource={resource} onRetry={retry} label="Loading identifiers">
            {({ items }) =>
              items.length === 0 ? (
                <EmptyState title="No identifiers">
                  {status ? "None match this filter." : "No regulatory identifier has been recorded for this School."}
                </EmptyState>
              ) : (
                <DataTable
                  label="Regulatory identifiers"
                  rows={items}
                  rowKey={(row) => row.id}
                  columns={[
                    { header: "Type", cell: (r) => typeLabel(r.identifier_type) },
                    {
                      header: "Value",
                      cell: (r) => (
                        <span className="text-left">
                          <span className="font-mono">{r.identifier_value}</span>
                          {r.value_masked && (
                            <span className="block text-xs text-secondary">
                              Hidden in part or whole: sensitive identifiers are shown in full only to those who manage or verify them.
                            </span>
                          )}
                        </span>
                      ),
                    },
                    { header: "Issued by", cell: (r) => r.issuing_authority },
                    { header: "Effective", cell: (r) => span(r.effective_from, r.effective_to) },
                    {
                      header: "State",
                      cell: (r) => {
                        const state = r.effective_status ?? r.status;
                        return <Badge tone={STATE_TONE[state] ?? "grey"}>{humanize(state)}</Badge>;
                      },
                    },
                    {
                      header: "Verification",
                      cell: (r) => (
                        <span className="text-left">
                          {verificationLabel(r.verification_status)}
                          {r.verified_at && <span className="block text-xs text-secondary">{verifiedOn(r.verified_at)}</span>}
                        </span>
                      ),
                    },
                    {
                      header: "Actions",
                      align: "right",
                      cell: (r) =>
                        r.status === "RETIRED" ? null : (
                          <span className="flex flex-wrap justify-end gap-2">
                            {canVerify && r.status === "ACTIVE" && r.effective_status !== "EXPIRED" && (
                              <Button aria-label={`Verify ${typeLabel(r.identifier_type)}`} onClick={() => { setNotice(null); setDialog({ kind: "verify", row: r }); }}>
                                Verify
                              </Button>
                            )}
                            {canManage && (
                              <Button aria-label={`Retire ${typeLabel(r.identifier_type)}`} onClick={() => { setNotice(null); setDialog({ kind: "retire", row: r }); }}>
                                Retire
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
        </div>
        {dialog?.kind === "add" && (
          <AddDialog orgId={orgId} schoolId={schoolId} onClose={close} onDone={() => void done("Identifier recorded.")} />
        )}
        {dialog?.kind === "verify" && (
          <VerifyDialog
            title={`Verify ${typeLabel(dialog.row.identifier_type)}`}
            current={dialog.row.verification_status}
            action={(verification_status, verification_notes) =>
              verifySchoolIdentifier(orgId, schoolId, dialog.row.id, {
                expected_row_version: dialog.row.row_version,
                verification_status,
                verification_notes,
              })
            }
            onClose={close}
            onDone={() => void done("Verification recorded.")}
            onStale={() => void done("Reloaded the latest identifiers.")}
          />
        )}
        {dialog?.kind === "retire" && (
          <RetireDialog
            title="Retire identifier"
            intro={`Retiring marks this ${typeLabel(dialog.row.identifier_type)} as no longer in use. The record is kept.`}
            action={(change_reason) =>
              retireSchoolIdentifier(orgId, schoolId, dialog.row.id, {
                expected_row_version: dialog.row.row_version,
                change_reason,
              })
            }
            onClose={close}
            onDone={() => void done(`Identifier retired on ${dayLabel(todayAtInstitution())}. It stays on record.`)}
            onStale={() => void done("Reloaded the latest identifiers.")}
          />
        )}
      </Section>
    </div>
  );
}

function AddDialog({ orgId, schoolId, onClose, onDone }: { orgId: number; schoolId: number; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ type: "UDISE_PLUS", value: "", authority: "", jurisdiction: "", from: todayAtInstitution(), to: "", reason: "" });
  const [sensitivity, setSensitivity] = useState("SENSITIVE");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit() {
    const problems: Record<string, string> = {};
    if (!f.value.trim()) problems.value = "Enter the identifier.";
    if (!f.authority.trim()) problems.authority = "Enter the issuing authority.";
    if (!f.from) problems.from = "Enter the date it takes effect.";
    if (f.to && f.from && f.to <= f.from) problems.to = "The end date must be after the start date.";
    if (!f.reason.trim()) problems.reason = "Say why this is being recorded.";
    setErrors(problems);
    if (Object.keys(problems).length) return;
    const result = await run(() =>
      createSchoolIdentifier(orgId, schoolId, {
        identifier_type: f.type,
        identifier_value: f.value.trim(),
        ...(f.type === OTHER ? { sensitivity } : {}),
        issuing_authority: f.authority.trim(),
        jurisdiction: f.jurisdiction.trim() || null,
        effective_from: f.from,
        effective_to: f.to || null,
        change_reason: f.reason.trim(),
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Add identifier" submitLabel="Record identifier" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Identifier type">
        {(props) => (
          <Select {...props} value={f.type} onChange={set("type")}>
            {Object.entries(TYPES).map(([code, label]) => (
              <option key={code} value={code}>{label}</option>
            ))}
          </Select>
        )}
      </FormField>
      {f.type === OTHER && <SensitivityField value={sensitivity} onChange={setSensitivity} />}
      <FormField label="Identifier" error={errors.value}>
        {(props) => <Input {...props} maxLength={120} autoComplete="off" value={f.value} onChange={set("value")} />}
      </FormField>
      <FormField label="Issuing authority" error={errors.authority}>
        {(props) => <Input {...props} maxLength={160} value={f.authority} onChange={set("authority")} />}
      </FormField>
      <FormField label="Jurisdiction" optional>
        {(props) => <Input {...props} maxLength={80} value={f.jurisdiction} onChange={set("jurisdiction")} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Effective from" error={errors.from}>
          {(props) => <Input {...props} type="date" value={f.from} onChange={set("from")} />}
        </FormField>
        <FormField label="Effective until" optional error={errors.to} hint="It stops applying on this date.">
          {(props) => <Input {...props} type="date" value={f.to} onChange={set("to")} />}
        </FormField>
      </div>
      <FormField label="Reason for recording" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.reason} onChange={set("reason")} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage identifiers." />
    </FormDialog>
  );
}
