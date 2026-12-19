"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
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
  createIdentifier,
  listIdentifiers,
  retireIdentifier,
  verifyIdentifier,
  type Identifier,
  type LegalOptions,
  type LegalProfile,
} from "@/lib/api/legal-entity";
import type { Organization } from "@/lib/api/organizations";
import { SensitivityField } from "./sensitivity-field";
import { useResource } from "@/lib/use-resource";

import {
  dayLabel,
  humanize,
  IDENTIFIER_LABELS,
  todayIn,
  TRUST_IDENTIFIER_TYPES,
  VERIFICATION_LABELS,
  VERIFICATION_STATUSES,
} from "./legal-common";

type Dialog = { kind: "add" } | { kind: "verify" | "retire"; row: Identifier } | null;

const STATE_TONE: Record<string, "green" | "grey" | "amber" | "red" | "blue"> = {
  ACTIVE: "green",
  FUTURE: "blue",
  EXPIRED: "amber",
  HISTORICAL: "grey",
  RETIRED: "grey",
};

/** Statutory and registration identifiers of the Trust (Trust-scope institutional identifiers). */
export function IdentifiersSection({
  trust,
  profile,
  options,
  canManage,
  canVerify,
}: {
  trust: Organization;
  profile: LegalProfile | null;
  options: LegalOptions | null;
  canManage: boolean;
  canVerify: boolean;
}) {
  const { resource, reload, retry } = useResource(() => listIdentifiers(trust.id), `legal-ids-${trust.id}`);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const suggested = options?.items.find((item) => item.code === profile?.entity_type)?.suggested_identifier_types ?? [];

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await reload();
  }

  return (
    <Section
      title="Registration & identifiers"
      actions={
        canManage ? (
          <Button variant="primary" onClick={() => setDialog({ kind: "add" })}>
            Add identifier
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-secondary">
          The registration number is part of the legal profile. These are the other statutory
          identifiers. VEENAKSHARA checks the format of PAN, TAN and GSTIN only. A verification here is
          a record kept by your institution, not a check by a government authority.
        </p>
        {suggested.length > 0 && (
          <p className="text-xs text-secondary">
            Identifiers that usually go with this entity type: {suggested.map((c) => IDENTIFIER_LABELS[c] ?? humanize(c)).join(", ")}. None is required.
          </p>
        )}
        {notice && <Notice tone="success">{notice}</Notice>}
        <ResourceView resource={resource} onRetry={retry} label="Loading identifiers">
          {({ items }) => {
            const masked = items.some((row) => row.value_masked);
            return items.length === 0 ? (
              <EmptyState title="No identifiers recorded">
                {canManage ? "Add the identifiers your institution holds." : "None have been recorded for this Trust."}
              </EmptyState>
            ) : (
              <div className="space-y-3">
                {masked && (
                  <Notice>
                    Some values are masked. Your permissions do not include managing or verifying
                    identifiers, so only the last four characters are shown.
                  </Notice>
                )}
                <DataTable
                  label="Statutory identifiers"
                  rows={items}
                  rowKey={(row) => row.id}
                  columns={[
                    { header: "Type", cell: (r) => IDENTIFIER_LABELS[r.identifier_type] ?? humanize(r.identifier_type) },
                    {
                      header: "Value",
                      cell: (r) => (
                        <span>
                          <span className="font-mono">{r.identifier_value}</span>
                          {r.value_masked && <span className="ml-2 text-xs text-secondary">(masked)</span>}
                        </span>
                      ),
                    },
                    { header: "Issued by", cell: (r) => r.issuing_authority },
                    {
                      header: "Effective",
                      cell: (r) => `${dayLabel(r.effective_from)} – ${r.effective_to ? dayLabel(r.effective_to) : "open"}`,
                    },
                    {
                      header: "State",
                      cell: (r) => {
                        const state = r.effective_status ?? r.status;
                        return <Badge tone={STATE_TONE[state] ?? "grey"}>{humanize(state)}</Badge>;
                      },
                    },
                    { header: "Verification", cell: (r) => VERIFICATION_LABELS[r.verification_status] ?? humanize(r.verification_status) },
                    {
                      header: "Actions",
                      align: "right",
                      cell: (r) =>
                        r.status === "RETIRED" ? null : (
                          <span className="flex flex-wrap justify-end gap-2">
                            {canVerify && (
                              <Button onClick={() => setDialog({ kind: "verify", row: r })}>Verify</Button>
                            )}
                            {canManage && (
                              <Button onClick={() => setDialog({ kind: "retire", row: r })}>Retire</Button>
                            )}
                          </span>
                        ),
                    },
                  ]}
                />
              </div>
            );
          }}
        </ResourceView>
      </div>
      {dialog?.kind === "add" && (
        <AddIdentifierDialog
          trust={trust}
          onClose={() => setDialog(null)}
          onDone={() => done("Identifier recorded.")}
        />
      )}
      {dialog?.kind === "verify" && (
        <VerifyIdentifierDialog
          trustId={trust.id}
          row={dialog.row}
          onClose={() => setDialog(null)}
          onDone={() => done("Verification recorded.")}
          onStale={() => void done("Reloaded the latest identifiers.")}
        />
      )}
      {dialog?.kind === "retire" && (
        <RetireIdentifierDialog
          trustId={trust.id}
          row={dialog.row}
          onClose={() => setDialog(null)}
          onDone={() => done("Identifier retired. It stays on record.")}
          onStale={() => void done("Reloaded the latest identifiers.")}
        />
      )}
    </Section>
  );
}

function AddIdentifierDialog({
  trust,
  onClose,
  onDone,
}: {
  trust: Organization;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const today = todayIn(trust.timezone);
  const [type, setType] = useState<string>(TRUST_IDENTIFIER_TYPES[0]);
  const [value, setValue] = useState("");
  const [authority, setAuthority] = useState("");
  const [jurisdiction, setJurisdiction] = useState("");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [sensitivity, setSensitivity] = useState("SENSITIVE");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const problems: Record<string, string> = {};
    if (!value.trim()) problems.value = "Enter the identifier.";
    if (!authority.trim()) problems.authority = "Enter the issuing authority.";
    if (!from) problems.from = "Enter the date it takes effect.";
    if (to && from && to < from) problems.to = "The end date cannot be before the start date.";
    if (!reason.trim()) problems.reason = "Say why this is being recorded.";
    setErrors(problems);
    if (Object.keys(problems).length) return;
    const result = await run(() =>
      createIdentifier(trust.id, {
        identifier_type: type,
        identifier_value: value.trim(),
        ...(type === "OTHER_INSTITUTIONAL" ? { sensitivity } : {}),
        issuing_authority: authority.trim(),
        jurisdiction: jurisdiction.trim() || null,
        effective_from: from,
        effective_to: to || null,
        change_reason: reason.trim(),
      }),
    );
    if (result?.ok) {
      setValue("");
      await onDone();
    }
  }

  return (
    <FormDialog title="Add identifier" submitLabel="Record identifier" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Identifier type">
        {(props) => (
          <Select {...props} value={type} onChange={(e) => setType(e.target.value)}>
            {TRUST_IDENTIFIER_TYPES.map((t) => (
              <option key={t} value={t}>{IDENTIFIER_LABELS[t]}</option>
            ))}
          </Select>
        )}
      </FormField>
      {type === "OTHER_INSTITUTIONAL" && <SensitivityField value={sensitivity} onChange={setSensitivity} />}
      <FormField
        label="Identifier"
        error={errors.value}
        hint="Format is checked for PAN, TAN and GSTIN. A correct format does not mean the authority has issued it."
      >
        {(props) => <Input {...props} maxLength={120} autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} />}
      </FormField>
      <FormField label="Issuing authority" error={errors.authority}>
        {(props) => <Input {...props} maxLength={160} value={authority} onChange={(e) => setAuthority(e.target.value)} />}
      </FormField>
      <FormField label="Jurisdiction" optional>
        {(props) => <Input {...props} maxLength={80} value={jurisdiction} onChange={(e) => setJurisdiction(e.target.value)} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Effective from" error={errors.from}>
          {(props) => <Input {...props} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Effective until" optional error={errors.to}>
          {(props) => <Input {...props} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Reason for recording" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage identifiers." />
    </FormDialog>
  );
}

function VerifyIdentifierDialog({
  trustId,
  row,
  onClose,
  onDone,
  onStale,
}: {
  trustId: number;
  row: Identifier;
  onClose: () => void;
  onDone: () => Promise<void>;
  onStale: () => void;
}) {
  const [status, setStatus] = useState(row.verification_status);
  const [notes, setNotes] = useState("");
  const { pending, failure, run } = useAction();

  async function submit() {
    const result = await run(() =>
      verifyIdentifier(trustId, row.id, {
        expected_row_version: row.row_version,
        verification_status: status,
        verification_notes: notes.trim() || null,
      }),
    );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title={`Verify ${IDENTIFIER_LABELS[row.identifier_type] ?? "identifier"}`} submitLabel="Record verification" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        This records how your institution checked the identifier. It is not a check by a government authority.
      </p>
      <FormField label="Verification status">
        {(props) => (
          <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
            {VERIFICATION_STATUSES.map((s) => (
              <option key={s} value={s}>{VERIFICATION_LABELS[s]}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Notes" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to verify identifiers." onReload={onStale} />
    </FormDialog>
  );
}

function RetireIdentifierDialog({
  trustId,
  row,
  onClose,
  onDone,
  onStale,
}: {
  trustId: number;
  row: Identifier;
  onClose: () => void;
  onDone: () => Promise<void>;
  onStale: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!reason.trim()) return setError("Say why this identifier is being retired.");
    setError(undefined);
    const result = await run(() =>
      retireIdentifier(trustId, row.id, { expected_row_version: row.row_version, change_reason: reason.trim() }),
    );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title="Retire identifier" submitLabel="Retire identifier" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Retiring marks this {IDENTIFIER_LABELS[row.identifier_type] ?? "identifier"} as no longer in use. The record is kept and cannot be deleted.
      </p>
      <FormField label="Reason" error={error}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage identifiers." onReload={onStale} />
    </FormDialog>
  );
}
