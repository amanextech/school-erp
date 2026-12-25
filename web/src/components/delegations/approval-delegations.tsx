"use client";

/**
 * Temporary approval delegation for one School (SCH-014). What is offered here is a convenience:
 * the server decides who may grant, who is eligible and what each delegation covers.
 */

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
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
import type { ApiResult } from "@/lib/api/client";
import { listMembers, type Member } from "@/lib/api/organizations";
import { isCapacityApproval, listApprovalPolicyRules, type ApprovalPolicyRule } from "@/lib/api/policies";
import {
  grantApprovalDelegation,
  listApprovalDelegations,
  revokeApprovalDelegation,
  type Delegation,
} from "@/lib/api/rbac";
import { formatDateTime, todayAtInstitution } from "@/lib/format";
import { institutionDayEnd, institutionDayStart, institutionZone } from "@/lib/institution-time";
import { useResource } from "@/lib/use-resource";

import {
  DelegationState,
  RevokeDelegationDialog,
  memberName,
  memberNames,
} from "./delegation-common";

const ruleLabel = (rule: ApprovalPolicyRule) =>
  `${rule.rule_code} (${rule.scope_type === "TENANT" ? "Trust rule" : "School rule"}, seat capacity)`;

export function ApprovalDelegations({
  orgId,
  schoolId,
  currentUserId,
  canAssign,
  canListMembers,
  holds,
}: {
  orgId: number;
  schoolId: number;
  currentUserId: number | undefined;
  canAssign: boolean;
  canListMembers: boolean;
  /** Whether the signed-in person holds a permission at this School. */
  holds: (permission: string) => boolean;
}) {
  const [granting, setGranting] = useState(false);
  const [revoking, setRevoking] = useState<Delegation | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const list = useResource(
    () => listApprovalDelegations(orgId, { schoolId, includeRevoked: true }),
    `approval-delegations-${orgId}-${schoolId}`,
  );
  const rules = useResource(
    () => listApprovalPolicyRules(orgId, { schoolId }),
    `delegation-rules-${orgId}-${schoolId}`,
  );
  const members = useResource(
    async (): Promise<ApiResult<Member[]>> =>
      canListMembers ? listMembers(orgId, schoolId) : { ok: true, data: [] },
    `delegation-members-${orgId}-${schoolId}-${canListMembers}`,
  );

  const allRules = rules.resource.state === "ready" ? rules.resource.data.items : [];
  const allMembers = members.resource.state === "ready" ? members.resource.data : [];
  const name = memberNames(allMembers);
  const ruleName = (id: number | null) => {
    const rule = allRules.find((r) => r.id === id);
    return rule ? ruleLabel(rule) : "Approval rule no longer listed";
  };

  const today = todayAtInstitution();
  // A mandatory Trust rule cannot be delegated from a School, and an ended rule cannot be delegated.
  const delegable = allRules.filter(
    (rule) =>
      rule.status === "ACTIVE" &&
      rule.allow_delegation &&
      isCapacityApproval(rule.target_kind, rule.action_code) &&
      (rule.effective_to === null || rule.effective_to > today) &&
      (rule.scope_type === "SCHOOL" ? rule.school_id === schoolId : !rule.is_mandatory) &&
      holds(rule.approve_permission),
  );
  const colleagues = allMembers.filter(
    (m) => m.user_id !== currentUserId && m.membership_status === "ACTIVE" && m.account_status === "ACTIVE",
  );
  const mayGrant = canAssign && canListMembers;
  const ready = rules.resource.state === "ready" && members.resource.state === "ready";

  function changed(message: string) {
    setGranting(false);
    setRevoking(null);
    setFeedback(message);
    void list.reload();
  }

  return (
    <div className="space-y-4">
      <Notice>
        Delegation lets a colleague approve or reject seat capacity requests for you until the date you choose. It gives
        no other access, and nobody can decide a request they submitted themselves. Trust-wide delegations are shown for
        information and cannot be changed here.
      </Notice>
      {feedback && <Notice tone="success">{feedback}</Notice>}
      {mayGrant && ready && delegable.length === 0 && (
        <Notice tone="warning">
          No rule in force here can be delegated by you. A School rule must be active and have “Allow delegation” selected
          when it is created.
        </Notice>
      )}
      <Section
        title="Approval delegations"
        description="Who can currently, or could, decide approvals on someone else’s behalf. Dates and times are IST."
        actions={
          mayGrant && delegable.length > 0 ? (
            <Button variant="primary" onClick={() => setGranting(true)}>
              Delegate approval
            </Button>
          ) : undefined
        }
      >
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading delegations">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No delegations">No approval duty has been delegated for this School.</EmptyState>
            ) : (
              <DataTable
                label="Approval delegations"
                rows={data.items}
                rowKey={(row) => row.id}
                columns={[
                  { header: "Colleague", cell: (row) => <span className="font-medium text-heading">{name(row.recipient_membership_id)}</span> },
                  { header: "Given by", cell: (row) => name(row.grantor_membership_id) },
                  { header: "Approval rule", cell: (row) => <span className="text-sm">{ruleName(row.approval_policy_rule_id)}</span> },
                  {
                    header: "Period",
                    cell: (row) => (
                      <span className="text-sm">
                        {formatDateTime(row.starts_at)} to {row.ends_at ? formatDateTime(row.ends_at) : "no end date"}
                      </span>
                    ),
                  },
                  { header: "Reason", cell: (row) => <span className="text-sm">{row.reason}</span> },
                  { header: "Status", cell: (row) => <DelegationState delegation={row} /> },
                  {
                    header: "Action",
                    cell: (row) => {
                      if (row.scope_type === "TENANT") {
                        return <span className="text-xs text-secondary">Trust-wide (read-only)</span>;
                      }
                      if (row.can_revoke !== true || row.effective_state === "EXPIRED") {
                        return <span className="text-xs text-secondary">—</span>;
                      }
                      return (
                        <Button
                          onClick={() => setRevoking(row)}
                          aria-label={`Revoke delegation to ${name(row.recipient_membership_id)}`}
                        >
                          Revoke
                        </Button>
                      );
                    },
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>

      {granting && (
        <GrantDialog
          orgId={orgId}
          schoolId={schoolId}
          rules={delegable}
          colleagues={colleagues}
          today={today}
          onClose={() => setGranting(false)}
          onDone={(holder) => changed(`Approval duty delegated to ${holder}.`)}
        />
      )}
      {revoking && (
        <RevokeDelegationDialog
          delegation={revoking}
          holder={name(revoking.recipient_membership_id)}
          revoke={(version, reason) =>
            revokeApprovalDelegation(orgId, revoking.id, { expected_row_version: version, reason })
          }
          onClose={() => setRevoking(null)}
          onDone={() => changed(`Delegation to ${name(revoking.recipient_membership_id)} revoked.`)}
          onConflict={() => void list.reload()}
        />
      )}
    </div>
  );
}

function GrantDialog({
  orgId,
  schoolId,
  rules,
  colleagues,
  today,
  onClose,
  onDone,
}: {
  orgId: number;
  schoolId: number;
  rules: ApprovalPolicyRule[];
  colleagues: Member[];
  today: string;
  onClose: () => void;
  onDone: (holder: string) => void;
}) {
  const [recipient, setRecipient] = useState("");
  const [ruleId, setRuleId] = useState(rules.length === 1 ? String(rules[0].id) : "");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const action = useAction();

  async function submit() {
    const found: Record<string, string> = {};
    if (!recipient) found.recipient = "Choose a colleague.";
    if (!ruleId) found.rule = "Choose the approval rule.";
    if (!from) found.from = "Choose the start date.";
    else if (from < today) found.from = "The start date cannot be in the past.";
    if (!to) found.to = "Choose the end date. A delegation always ends.";
    else if (to < (from || today)) found.to = "The end date cannot be before the start date.";
    if (!reason.trim()) found.reason = "Say why this is needed.";
    setErrors(found);
    const rule = rules.find((r) => String(r.id) === ruleId);
    const colleague = colleagues.find((m) => String(m.membership_id) === recipient);
    if (Object.keys(found).length > 0 || !rule || !colleague) return;
    const result = await action.run(async () => {
      const zone = await institutionZone(orgId, schoolId);
      return grantApprovalDelegation(orgId, {
        approval_policy_rule_id: rule.id,
        recipient_membership_id: colleague.membership_id,
        permission_code: rule.approve_permission,
        scope_type: "SCHOOL",
        school_id: schoolId,
        reason: reason.trim(),
        // Starting today means now; a later date starts at the beginning of that day.
        starts_at: from === today ? null : institutionDayStart(from, zone),
        ends_at: institutionDayEnd(to, zone),
        is_continuing: false,
      });
    });
    if (result?.ok) onDone(memberName(colleague));
  }

  return (
    <FormDialog title="Delegate approval" submitLabel="Delegate" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={action.failure} forbidden="You do not have permission to delegate this approval." />
      <FormField label="Colleague" error={errors.recipient} hint="Active colleagues of this School.">
        {(props) => (
          <Select {...props} value={recipient} onChange={(e) => setRecipient(e.target.value)}>
            <option value="">Choose…</option>
            {colleagues.map((m) => (
              <option key={m.membership_id} value={m.membership_id}>
                {memberName(m)}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Approval rule" error={errors.rule}>
        {(props) => (
          <Select {...props} value={ruleId} onChange={(e) => setRuleId(e.target.value)}>
            <option value="">Choose…</option>
            {rules.map((rule) => (
              <option key={rule.id} value={rule.id}>
                {ruleLabel(rule)}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Start date" error={errors.from}>
          {(props) => <Input {...props} type="date" min={today} value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="End date" error={errors.to} hint="Ends at the close of this day (IST).">
          {(props) => <Input {...props} type="date" min={from || today} value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
    </FormDialog>
  );
}
