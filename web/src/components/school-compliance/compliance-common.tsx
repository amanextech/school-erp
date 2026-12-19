"use client";

/** What the regulatory and compliance screens of one School share. */

import { useParams, usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { dayLabel, VERIFICATION_LABELS, VERIFICATION_STATUSES, humanize } from "@/components/trusts/legal-common";
import { useTrust } from "@/components/trusts/trust-shell";
import { FormDialog, FormField, Select, Tabs, Textarea } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import { formatDate } from "@/lib/format";
import { useAccess } from "@/lib/session";

import { complianceLinks } from "./compliance-links";

/** The School in the address, and what the signed-in person may do in it. */
export function useSchoolCompliance() {
  const params = useParams<{ schoolId: string }>();
  const schoolId = Number(params.schoolId);
  const { trust, selectedSchool } = useTrust();
  const { can } = useAccess(trust.id);
  return {
    orgId: trust.id,
    schoolId,
    schoolName: selectedSchool?.id === schoolId ? selectedSchool.name : undefined,
    can: (code: string) => can(code, schoolId),
  };
}

export function ComplianceFrame({ children }: { children: ReactNode }) {
  const { orgId, schoolId, schoolName, can } = useSchoolCompliance();
  const pathname = usePathname();
  return (
    <div className="space-y-4">
      {schoolName && <p className="text-sm text-secondary">School: {schoolName}</p>}
      <Tabs
        label="Regulatory and compliance"
        items={complianceLinks(orgId, schoolId, can).map(({ href, label }) => ({
          href,
          label,
          current: pathname === href,
        }))}
      />
      {children}
    </div>
  );
}

export const verificationLabel = (status: string) => VERIFICATION_LABELS[status] ?? humanize(status);

export const verifiedOn = (at: string | null) => (at ? formatDate(at) : "");

export const span = (from: string | null, to: string | null) =>
  `${from ? dayLabel(from) : "Not stated"} – ${to ? dayLabel(to) : "open"}`;

export const NOT_GOVERNMENT =
  "Verification here is your institution’s own record. It is not verification by a government authority.";

/** Record how the institution checked something. */
export function VerifyDialog<T>({
  title,
  current,
  withNotes = true,
  action,
  onDone,
  onClose,
  onStale,
}: {
  title: string;
  current: string;
  /** Affiliation verification has no notes field. */
  withNotes?: boolean;
  action: (status: string, notes: string | null) => Promise<ApiResult<T>>;
  onDone: () => void;
  onClose: () => void;
  onStale: () => void;
}) {
  const [status, setStatus] = useState(current);
  const [notes, setNotes] = useState("");
  const { pending, failure, run } = useAction();

  async function submit() {
    const result = await run(() => action(status, notes.trim() || null));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={title} submitLabel="Record verification" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">{NOT_GOVERNMENT}</p>
      <FormField label="Verification status">
        {(props) => (
          <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
            {VERIFICATION_STATUSES.map((s) => (
              <option key={s} value={s}>{VERIFICATION_LABELS[s]}</option>
            ))}
          </Select>
        )}
      </FormField>
      {withNotes && (
        <FormField label="Notes" optional>
          {(props) => <Textarea {...props} rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
        </FormField>
      )}
      <ActionError failure={failure} forbidden="You don’t have permission to record a verification." onReload={onStale} />
    </FormDialog>
  );
}

/** Retire (never delete) a record, with the reason the server keeps. */
export function RetireDialog<T>({
  title,
  intro,
  action,
  onDone,
  onClose,
  onStale,
}: {
  title: string;
  intro: string;
  action: (reason: string) => Promise<ApiResult<T>>;
  onDone: () => void;
  onClose: () => void;
  onStale: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!reason.trim()) return setError("Say why this is being retired.");
    setError(undefined);
    const result = await run(() => action(reason.trim()));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={title} submitLabel={title} danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">{intro}</p>
      <FormField label="Reason" error={error}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to retire this record." onReload={onStale} />
    </FormDialog>
  );
}
