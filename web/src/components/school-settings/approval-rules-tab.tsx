"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  Checkbox,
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
import {
  THRESHOLD_OPERATOR_LABELS,
  formatApprovalPermission,
  isCapacityApproval,
  activateApprovalPolicyRule,
  createApprovalPolicyRule,
  formatPrecedenceTier,
  formatThreshold,
  listApprovalPolicyRules,
  resolveApprovalPolicyRule,
  retireApprovalPolicyRule,
  type ApprovalPolicyRule,
  type ApprovalRuleResolution,
  type ThresholdOperator,
} from "@/lib/api/policies";
import { formatDate } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

const STATUS_OPTIONS = ["", "DRAFT", "ACTIVE", "RETIRED", "CANCELLED"] as const;
const STATUS_OPTION_LABELS: Record<string, string> = {
  DRAFT: "Draft",
  ACTIVE: "Active",
  RETIRED: "Retired",
  CANCELLED: "Cancelled",
};
function RuleStatus({ status }: { status: string }) {
  const tone = status === "ACTIVE" ? "green" : status === "DRAFT" ? "amber" : "grey";
  return <Badge tone={tone}>{STATUS_OPTION_LABELS[status] ?? status}</Badge>;
}
// The one approval a School can set up and preview today.
const CAPACITY_APPROVAL = { targetKind: "CAPACITY_PLAN", actionCode: "APPROVE" } as const;
const SCOPE_OPTIONS = [
  { value: "", label: "All applicable scopes" },
  { value: "SCHOOL", label: "School rules" },
  { value: "TENANT", label: "Inherited Trust rules" },
] as const;

export function ApprovalRulesTab({
  orgId,
  schoolId,
  canManage,
}: {
  orgId: number;
  schoolId: number;
  canManage: boolean;
}) {
  const [statusFilter, setStatusFilter] = useState("");
  const [scopeFilter, setScopeFilter] = useState("");
  const [creating, setCreating] = useState(false);
  const [retiring, setRetiring] = useState<ApprovalPolicyRule | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const action = useAction();

  // The server answers a School with its own and inherited Trust rules whatever scope is asked
  // for, so the scope filter is applied to that answer here.
  const rules = useResource(
    () => listApprovalPolicyRules(orgId, { schoolId, status: statusFilter || undefined }),
    `approval-rules-${orgId}-${schoolId}-${statusFilter}`,
  );
  const inScope = (rule: ApprovalPolicyRule) => !scopeFilter || rule.scope_type === scopeFilter;

  // Resolver state
  const [resolveAsOf, setResolveAsOf] = useState("");
  const [resolveCapacity, setResolveCapacity] = useState("");
  const [resolution, setResolution] = useState<ApprovalRuleResolution | null>(null);
  const resolveCall = useAction();

  async function onResolve(event: FormEvent) {
    event.preventDefault();
    setResolution(null);
    const parsedCap = resolveCapacity.trim() !== "" ? Number(resolveCapacity) : undefined;
    const result = await resolveCall.run(() =>
      resolveApprovalPolicyRule(orgId, {
        // Every rule for this kind of request is considered, whatever its code.
        ruleCode: "*",
        ...CAPACITY_APPROVAL,
        schoolId,
        asOf: resolveAsOf || undefined,
        plannedCapacity: parsedCap !== undefined && Number.isInteger(parsedCap) ? parsedCap : undefined,
      }),
    );
    if (result && result.ok) setResolution(result.data);
  }

  async function onActivate(rule: ApprovalPolicyRule) {
    setFeedback(null);
    const result = await action.run(() =>
      activateApprovalPolicyRule(orgId, rule.id, { expected_row_version: rule.row_version }),
    );
    if (result && result.ok) {
      setFeedback(`Rule "${rule.rule_code}" is now active.`);
      rules.reload();
    }
  }

  return (
    <div className="space-y-4">
      <Notice>
        <strong>Which rule applies:</strong> a mandatory Trust rule always comes first, and a School
        rule cannot replace it. Where there is none, a School rule applies before an ordinary Trust
        rule. Within each, a rule whose seat threshold matches applies before one without a
        threshold. Each request needs one approval. To review or decide submitted requests, open{" "}
        <Link href={`/trusts/${orgId}/approvals`} className={linkClass}>
          Approval Requests
        </Link>
        .
      </Notice>

      {feedback && <Notice tone="success">{feedback}</Notice>}
      <ActionError failure={action.failure} />

      <Section
        title="Approval policy rules"
        description="This School’s rules and the Trust rules it inherits. Dates use IST (Asia/Kolkata)."
        actions={
          canManage ? (
            <Button variant="primary" onClick={() => setCreating(true)}>
              New School rule
            </Button>
          ) : undefined
        }
      >
        <div className="mb-3 flex flex-wrap gap-3">
          <FormField label="Scope">
            {(props) => (
              <Select
                {...props}
                value={scopeFilter}
                onChange={(e) => setScopeFilter(e.target.value)}
              >
                {SCOPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Status">
            {(props) => (
              <Select
                {...props}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                {STATUS_OPTIONS.map((s) => (
                  <option key={s || "all"} value={s}>
                    {s ? STATUS_OPTION_LABELS[s] : "All statuses"}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>

        <ResourceView resource={rules.resource} onRetry={rules.retry} label="Loading approval rules">
          {(data) => {
            const items = data.items.filter(inScope);
            const mandatory = data.items.some(
              (r) => r.scope_type === "TENANT" && r.is_mandatory && r.status === "ACTIVE",
            );
            return items.length === 0 ? (
              <EmptyState title="No approval rules found">
                {scopeFilter || statusFilter
                  ? "No rules match the current filters."
                  : "No Trust or School approval rules have been recorded yet."}
              </EmptyState>
            ) : (
              <div className="space-y-3">
              {mandatory && (
                <Notice tone="warning">
                  A mandatory Trust rule is in force. It takes precedence over any School rule for the
                  same kind of request and can only be changed by the Trust.
                </Notice>
              )}
              <DataTable
                label="Approval policy rules"
                cardsBelow="xl"
                rows={items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Rule",
                    cell: (row) => (
                      <div>
                        <div className="font-medium text-heading">{row.rule_code}</div>
                        <div className="text-xs text-secondary">
                          {isCapacityApproval(row.target_kind, row.action_code)
                            ? "Seat capacity approval"
                            : `${row.target_kind} · ${row.action_code}`}
                        </div>
                        <div className="mt-1 text-xs text-secondary">
                          <div>Asks: {formatApprovalPermission(row.create_permission)}</div>
                          <div>Decides: {formatApprovalPermission(row.approve_permission)}</div>
                          <div>{row.allow_delegation ? "Delegation allowed" : "Delegation not allowed"}</div>
                        </div>
                      </div>
                    ),
                  },
                  {
                    header: "Scope",
                    cell: (row) => (
                      <div className="space-y-1">
                        <span className="text-sm text-heading">
                          {row.scope_type === "TENANT"
                            ? row.is_mandatory
                              ? "Mandatory Trust"
                              : "Trust (Inherited)"
                            : "School"}
                        </span>
                        {row.scope_type === "TENANT" && row.is_mandatory && (
                          <div className="text-xs text-secondary">Cannot be overridden</div>
                        )}
                      </div>
                    ),
                  },
                  {
                    header: "Effective (IST)",
                    cell: (row) => (
                      <span className="text-sm whitespace-nowrap">
                        {formatDate(row.effective_from)}
                        {row.effective_to ? ` → ${formatDate(row.effective_to)}` : " onward"}
                      </span>
                    ),
                    nowrap: true,
                  },
                  {
                    header: "Threshold",
                    cell: (row) => (
                      <span className="text-xs text-secondary whitespace-nowrap">
                        {formatThreshold(row.threshold_json)}
                      </span>
                    ),
                    nowrap: true,
                  },
                  {
                    header: "Validity",
                    cell: (row) => `${row.validity_hours}h`,
                    nowrap: true,
                  },
                  {
                    header: "Status",
                    cell: (row) => <RuleStatus status={row.status} />,
                    nowrap: true,
                  },
                  {
                    header: "Actions",
                    cell: (row) => {
                      const isInherited = row.scope_type === "TENANT";
                      if (!canManage || isInherited) {
                        return (
                          <span className="text-xs text-secondary">
                            {isInherited ? "Inherited (read-only)" : "Read-only"}
                          </span>
                        );
                      }
                      return (
                        <div className="flex flex-wrap gap-1.5">
                          {row.status === "DRAFT" && (
                            <Button
                              variant="secondary"
                              onClick={() => onActivate(row)}
                              disabled={action.pending}
                            >
                              Activate
                            </Button>
                          )}
                          {(row.status === "DRAFT" || row.status === "ACTIVE") && (
                            <Button
                              variant="secondary"
                              onClick={() => setRetiring(row)}
                              disabled={action.pending}
                            >
                              Retire
                            </Button>
                          )}
                        </div>
                      );
                    },
                  },
                ]}
              />
              </div>
            );
          }}
        </ResourceView>
      </Section>

      <Section
        title="Preview which rule applies"
        description="See which approval rule applies to a seat capacity request for this School on a given date."
      >
        <form onSubmit={onResolve} className="grid gap-3 sm:grid-cols-2">
          <FormField label="As of date (IST)">
            {(props) => (
              <Input
                {...props}
                type="date"
                value={resolveAsOf}
                onChange={(e) => setResolveAsOf(e.target.value)}
              />
            )}
          </FormField>
          <FormField label="Planned capacity" optional>
            {(props) => (
              <Input
                {...props}
                type="number"
                min={0}
                value={resolveCapacity}
                onChange={(e) => setResolveCapacity(e.target.value)}
                placeholder="e.g. 65"
              />
            )}
          </FormField>
          <div className="sm:col-span-2">
            <Button type="submit" variant="primary" disabled={resolveCall.pending}>
              Resolve rule
            </Button>
          </div>
        </form>
        <div className="mt-3">
          <ActionError failure={resolveCall.failure} />
        </div>
        {resolution && (
          <div className="mt-4 space-y-3">
            <DetailList
              items={[
                ["As of (IST)", formatDate(resolution.as_of)],
                ["Governing source", formatPrecedenceTier(resolution.governing_tier)],
                [
                  "Governing rule",
                  resolution.governing_rule
                    ? `${resolution.governing_rule.rule_code} (decided by: ${formatApprovalPermission(resolution.governing_rule.approve_permission).toLowerCase()})`
                    : "None in effect",
                ],
                [
                  "Governing threshold",
                  resolution.governing_rule
                    ? formatThreshold(resolution.governing_rule.threshold_json)
                    : "—",
                ],
                [
                  "Seats checked",
                  resolution.evaluated_metrics?.planned_capacity !== undefined
                    ? `${resolution.evaluated_metrics.planned_capacity} planned seats`
                    : "None supplied",
                ],
                [
                  "Mandatory Trust rule",
                  resolution.governing_rule?.is_mandatory ? "Yes (cannot be overridden)" : "No",
                ],
              ]}
            />
            {resolution.considered.length > 0 && (
              <DataTable
                label="Considered candidate rules"
                rows={resolution.considered}
                rowKey={(item) => `${item.tier}-${item.rule.id}`}
                columns={[
                  { header: "Tier", cell: (item) => formatPrecedenceTier(item.tier) },
                  { header: "Rule code", cell: (item) => item.rule.rule_code },
                  {
                    header: "Scope",
                    cell: (item) =>
                      item.rule.scope_type === "TENANT"
                        ? item.rule.is_mandatory
                          ? "Mandatory Trust"
                          : "Trust"
                        : "School",
                  },
                  {
                    header: "Effective (IST)",
                    cell: (item) =>
                      `${formatDate(item.rule.effective_from)}${
                        item.rule.effective_to ? ` → ${formatDate(item.rule.effective_to)}` : " onward"
                      }`,
                  },
                  { header: "Status", cell: (item) => <RuleStatus status={item.rule.status} /> },
                ]}
              />
            )}
          </div>
        )}
      </Section>

      {creating && (
        <CreateRuleDialog
          orgId={orgId}
          schoolId={schoolId}
          onClose={() => setCreating(false)}
          onCreated={(rule) => {
            setCreating(false);
            setFeedback(`Draft approval rule "${rule.rule_code}" created.`);
            rules.reload();
          }}
        />
      )}

      {retiring && (
        <RetireRuleDialog
          orgId={orgId}
          rule={retiring}
          onClose={() => setRetiring(null)}
          onRetired={() => {
            const code = retiring.rule_code;
            setRetiring(null);
            setFeedback(`Rule "${code}" retired. History remains preserved.`);
            rules.reload();
          }}
        />
      )}
    </div>
  );
}

function CreateRuleDialog({
  orgId,
  schoolId,
  onClose,
  onCreated,
}: {
  orgId: number;
  schoolId: number;
  onClose: () => void;
  onCreated: (rule: ApprovalPolicyRule) => void;
}) {
  const [ruleCode, setRuleCode] = useState("");
  const [allowDelegation, setAllowDelegation] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [validityHours, setValidityHours] = useState("72");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [changeReason, setChangeReason] = useState("");
  const [useThreshold, setUseThreshold] = useState(false);
  const [thresholdOp, setThresholdOp] = useState<ThresholdOperator>("GT");
  const [thresholdVal, setThresholdVal] = useState("60");
  const [thresholdUpper, setThresholdUpper] = useState("100");
  const action = useAction();

  function problems(): Record<string, string> {
    const found: Record<string, string> = {};
    const whole = (value: string) => /^\d+$/.test(value.trim());
    if (!ruleCode.trim()) found.ruleCode = "Enter a short code for this rule.";
    if (!whole(validityHours) || Number(validityHours) < 1 || Number(validityHours) > 720) {
      found.validityHours = "Enter whole hours from 1 to 720.";
    }
    if (!effectiveFrom) found.effectiveFrom = "Choose the first day of the rule.";
    if (effectiveTo && effectiveFrom && effectiveTo <= effectiveFrom) {
      found.effectiveTo = "The end date must be after the first day.";
    }
    if (useThreshold) {
      if (!whole(thresholdVal)) found.thresholdVal = "Enter a whole number of seats.";
      if (thresholdOp === "BETWEEN" && (!whole(thresholdUpper) || Number(thresholdUpper) < Number(thresholdVal))) {
        found.thresholdUpper = "Enter a whole number no lower than the threshold value.";
      }
    }
    if (!changeReason.trim()) found.changeReason = "Say why this rule is needed.";
    return found;
  }

  async function onSubmit() {
    const found = problems();
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const thresholdPayload =
      useThreshold
        ? {
            metric: "planned_capacity",
            operator: thresholdOp,
            value: Number(thresholdVal),
            ...(thresholdOp === "BETWEEN" ? { upper_value: Number(thresholdUpper) } : {}),
          }
        : null;
    const result = await action.run(() =>
      createApprovalPolicyRule(orgId, {
        scope_type: "SCHOOL",
        school_id: schoolId,
        rule_code: ruleCode.trim(),
        target_kind: CAPACITY_APPROVAL.targetKind,
        action_code: CAPACITY_APPROVAL.actionCode,
        create_permission: "academic.manage",
        approve_permission: "academic_capacity.approve",
        required_steps: 1,
        allow_delegation: allowDelegation,
        threshold_json: thresholdPayload,
        validity_hours: Number(validityHours),
        effective_from: effectiveFrom,
        effective_to: effectiveTo || null,
        change_reason: changeReason.trim(),
        is_mandatory: false,
      }),
    );
    if (result && result.ok) onCreated(result.data);
  }

  return (
    <FormDialog
      title="New School approval rule"
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel="Create draft rule"
      pending={action.pending}
    >
      <p className="text-sm text-secondary">
        School rules are created as drafts; activate the rule to start using it. They cannot replace
        or weaken a mandatory Trust rule for the same period.
      </p>
      <ActionError failure={action.failure} />
      <FormField label="Rule code" error={errors.ruleCode}>
        {(props) => (
          <Input
            {...props}
            value={ruleCode}
            onChange={(e) => setRuleCode(e.target.value)}
            maxLength={64}
            required
          />
        )}
      </FormField>
      <div className="rounded-control border border-line p-3">
        <div className="text-xs text-secondary">Approval type</div>
        <div className="text-sm font-medium text-heading">Seat capacity approval</div>
        <p className="mt-1 text-sm text-secondary">
          Staff who manage academic setup make these requests, and people who can approve seat
          capacity decide them.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <FormField label="Validity (hours)" error={errors.validityHours}>
          {(props) => (
            <Input
              {...props}
              type="number"
              min={1}
              max={720}
              value={validityHours}
              onChange={(e) => setValidityHours(e.target.value)}
              required
            />
          )}
        </FormField>
        <FormField label="Effective from (IST)" error={errors.effectiveFrom}>
          {(props) => (
            <Input
              {...props}
              type="date"
              value={effectiveFrom}
              onChange={(e) => setEffectiveFrom(e.target.value)}
              required
            />
          )}
        </FormField>
        <FormField label="Effective to (IST)" error={errors.effectiveTo}>
          {(props) => (
            <Input
              {...props}
              type="date"
              value={effectiveTo}
              onChange={(e) => setEffectiveTo(e.target.value)}
            />
          )}
        </FormField>
      </div>
      <div className="space-y-3 rounded-control border border-line p-3">
        <Checkbox
          checked={useThreshold}
          onChange={(e) => setUseThreshold(e.target.checked)}
        >
          Apply a seat threshold
        </Checkbox>
        <Checkbox
          checked={allowDelegation}
          onChange={(e) => setAllowDelegation(e.target.checked)}
          hint="Lets an authorised approver pass approval duty to a colleague for a limited time."
        >
          Allow delegation
        </Checkbox>
        {useThreshold && (
          <div className="grid gap-3 sm:grid-cols-3">
            <FormField label="Threshold operator">
              {(props) => (
                <Select
                  {...props}
                  value={thresholdOp}
                  onChange={(e) => setThresholdOp(e.target.value as ThresholdOperator)}
                >
                  {(Object.keys(THRESHOLD_OPERATOR_LABELS) as ThresholdOperator[]).map((op) => (
                    <option key={op} value={op}>
                      {THRESHOLD_OPERATOR_LABELS[op]}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
            <FormField label="Threshold value" error={errors.thresholdVal}>
              {(props) => (
                <Input
                  {...props}
                  type="number"
                  min={0}
                  value={thresholdVal}
                  onChange={(e) => setThresholdVal(e.target.value)}
                  required
                />
              )}
            </FormField>
            {thresholdOp === "BETWEEN" && (
              <FormField label="Upper value (inclusive)" error={errors.thresholdUpper}>
                {(props) => (
                  <Input
                    {...props}
                    type="number"
                    min={0}
                    value={thresholdUpper}
                    onChange={(e) => setThresholdUpper(e.target.value)}
                    required
                  />
                )}
              </FormField>
            )}
          </div>
        )}
      </div>
      <FormField label="Change reason" error={errors.changeReason}>
        {(props) => (
          <Textarea
            {...props}
            value={changeReason}
            onChange={(e) => setChangeReason(e.target.value)}
            maxLength={500}
            required
          />
        )}
      </FormField>
    </FormDialog>
  );
}

function RetireRuleDialog({
  orgId,
  rule,
  onClose,
  onRetired,
}: {
  orgId: number;
  rule: ApprovalPolicyRule;
  onClose: () => void;
  onRetired: () => void;
}) {
  const [reason, setReason] = useState("");
  const action = useAction();

  async function onSubmit() {
    const result = await action.run(() =>
      retireApprovalPolicyRule(orgId, rule.id, {
        expected_row_version: rule.row_version,
        change_reason: reason.trim(),
      }),
    );
    if (result && result.ok) onRetired();
  }

  return (
    <FormDialog
      title={`Retire rule "${rule.rule_code}"`}
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel="Retire rule"
      danger
      pending={action.pending}
    >
      <p className="text-sm text-secondary">
        The rule stops applying to requests and stays in the history as Retired. Delegations made
        under it stop taking effect.
      </p>
      <ActionError failure={action.failure} />
      <FormField label="Reason for retiring">
        {(props) => (
          <Textarea
            {...props}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={500}
            required
          />
        )}
      </FormField>
    </FormDialog>
  );
}
