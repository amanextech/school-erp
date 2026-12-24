"use client";

/** Pieces shared by delegation screens: names, states, IST day boundaries and early revocation. */

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Badge, FormDialog, FormField, Textarea, type BadgeTone } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import type { Member } from "@/lib/api/organizations";
import type { Delegation, DelegationEffectiveState } from "@/lib/api/rbac";

export function memberName(member: Member): string {
  const name = [member.first_name, member.last_name].filter(Boolean).join(" ").trim();
  return name || member.login_email || `Member #${member.membership_id}`;
}

export function memberNames(members: Member[]): (membershipId: number) => string {
  const names = new Map(members.map((m) => [m.membership_id, memberName(m)]));
  return (id) => names.get(id) ?? `Member #${id}`;
}

const STATES: Record<DelegationEffectiveState, [BadgeTone, string]> = {
  SCHEDULED: ["blue", "Scheduled"],
  ACTIVE: ["green", "Active"],
  INEFFECTIVE: ["amber", "Not in effect"],
  EXPIRED: ["grey", "Expired"],
  REVOKED: ["grey", "Revoked"],
  UNVERIFIED_TIME: ["amber", "Cannot be verified"],
};

const INEFFECTIVE_REASONS: Record<string, string> = {
  AUTHORITY_LAPSED: "The authority this was given from has ended.",
  RECIPIENT_INACTIVE: "The colleague’s account is not active.",
  SCHOOL_INACTIVE: "The School is not active.",
  RECIPIENT_NOT_IN_SCHOOL: "The colleague no longer belongs to this School.",
  GRANTOR_AUTHORITY_LOST: "The person who gave it no longer holds that authority.",
  APPROVAL_RULE_UNAVAILABLE: "The approval rule is no longer in force or no longer allows delegation.",
  RECIPIENT_RESTRICTED: "A restriction on the colleague’s account prevents it.",
};

export function DelegationState({ delegation }: { delegation: Delegation }) {
  const state = delegation.effective_state;
  const [tone, label] = STATES[state] ?? ["amber", "Cannot be verified"];
  let note: string | null = null;
  if (state === "INEFFECTIVE") {
    note = INEFFECTIVE_REASONS[delegation.ineffective_reason ?? ""] ?? "It grants nothing at present.";
  } else if (state === "UNVERIFIED_TIME") {
    note = "The system cannot confirm the time right now, so it cannot be verified and should not be relied on.";
  } else if (state === "REVOKED" && delegation.revocation_reason) {
    note = `Reason: ${delegation.revocation_reason}`;
  }
  return (
    <div className="space-y-1">
      <Badge tone={tone}>{label}</Badge>
      {note && <div className="max-w-xs text-xs text-secondary">{note}</div>}
    </div>
  );
}

/** The first and last moment of an institutional (IST) calendar date. India has no daylight saving. */
export const startOfDayIST = (date: string) => `${date}T00:00:00+05:30`;
export const endOfDayIST = (date: string) => `${date}T23:59:59+05:30`;

export function RevokeDelegationDialog({
  delegation,
  holder,
  revoke,
  onClose,
  onDone,
  onConflict,
}: {
  delegation: Delegation;
  holder: string;
  revoke: (expectedRowVersion: number, reason: string) => Promise<ApiResult<Delegation>>;
  onClose: () => void;
  onDone: () => void;
  onConflict: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const action = useAction();

  async function submit() {
    if (!reason.trim()) return setError("Say why this delegation is being revoked.");
    setError(undefined);
    const result = await action.run(() => revoke(delegation.row_version, reason.trim()));
    if (result?.ok) onDone();
    else if (result?.kind === "conflict") onConflict();
  }

  return (
    <FormDialog
      title={`Revoke delegation to ${holder}`}
      submitLabel="Revoke delegation"
      danger
      pending={action.pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        {holder} stops being able to decide requests under this delegation at once. Decisions already made are kept.
      </p>
      <ActionError failure={action.failure} forbidden="You do not have permission to revoke this delegation." />
      <FormField label="Reason" error={error}>
        {(props) => <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
    </FormDialog>
  );
}
