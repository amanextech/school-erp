"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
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
  StatusBadge,
  Textarea,
  linkClass,
} from "@/design-system";
import {
  THRESHOLD_OPERATOR_LABELS,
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

  const rules = useResource(
    () =>
      listApprovalPolicyRules(orgId, {
        schoolId,
        scopeType: scopeFilter || undefined,
        status: statusFilter || undefined,
      }),
    `approval-rules-${orgId}-${schoolId}-${scopeFilter}-${statusFilter}`,
  );

  // Resolver state
  const [resolveCode, setResolveCode] = useState("*");
  const [resolveTarget, setResolveTarget] = useState("CAPACITY_PLAN");
  const [resolveAction, setResolveAction] = useState("APPROVE");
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
        ruleCode: resolveCode.trim(),
        targetKind: resolveTarget.trim(),
        actionCode: resolveAction.trim(),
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
        <strong>Operational enforcement &amp; precedence:</strong> Capacity approval (
        <code>CAPACITY_PLAN</code> / <code>APPROVE</code>) is the active operational consumer of
        approval rules and supports typed <code>planned_capacity</code> thresholds. Precedence is:
        mandatory Trust rule → applicable School rule → ordinary Trust rule; within a tier, a
        matching threshold beats an unconditioned fallback. Multi-step workflows and delegation
        remain unsupported in this release (delegation depends on the RBAC initiative). To review or
        decide submitted requests, open{" "}
        <Link href={`/trusts/${orgId}/approvals`} className={linkClass}>
          Approval Requests
        </Link>
        .
      </Notice>

      {feedback && <Notice tone="success">{feedback}</Notice>}
      <ActionError failure={action.failure} />

      <Section
        title="Approval policy rules"
        description="Applicable School and inherited Trust approval rules for this School. Dates use IST (Asia/Kolkata)."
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
                    {s ? s : "All statuses"}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>

        <ResourceView resource={rules.resource} onRetry={rules.retry} label="Loading approval rules">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No approval rules found">
                {scopeFilter || statusFilter
                  ? "No rules match the current filters."
                  : "No Trust or School approval rules have been recorded yet."}
              </EmptyState>
            ) : (
              <DataTable
                label="Approval policy rules"
                rows={data.items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Rule",
                    cell: (row) => (
                      <div>
                        <div className="font-medium text-heading">{row.rule_code}</div>
                        <div className="text-xs text-secondary">
                          {row.target_kind} · {row.action_code}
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
                    header: "Permissions",
                    cell: (row) => (
                      <div className="text-xs text-secondary">
                        <div>Create: {row.create_permission}</div>
                        <div>Approve: {row.approve_permission}</div>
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
                    cell: (row) => <StatusBadge status={row.status} />,
                    nowrap: true,
                  },
                  {
                    header: "Version",
                    cell: (row) => `v${row.row_version}`,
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
            )
          }
        </ResourceView>
      </Section>

      <Section
        title="Resolve governing approval rule"
        description="Preview which configured rule governs a request type for this School on a given date."
      >
        <form onSubmit={onResolve} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <FormField label="Rule code">
            {(props) => (
              <Input
                {...props}
                value={resolveCode}
                onChange={(e) => setResolveCode(e.target.value)}
                placeholder="e.g. CAPACITY_PLAN_APPROVAL"
              />
            )}
          </FormField>
          <FormField label="Target kind">
            {(props) => (
              <Input
                {...props}
                value={resolveTarget}
                onChange={(e) => setResolveTarget(e.target.value)}
                placeholder="e.g. CAPACITY_PLAN"
              />
            )}
          </FormField>
          <FormField label="Action code">
            {(props) => (
              <Input
                {...props}
                value={resolveAction}
                onChange={(e) => setResolveAction(e.target.value)}
                placeholder="e.g. APPROVE"
              />
            )}
          </FormField>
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
          <FormField label="Planned capacity (optional)" optional>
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
          <div className="sm:col-span-2 lg:col-span-4">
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
                    ? `${resolution.governing_rule.rule_code} (#${resolution.governing_rule.id}, approve: ${resolution.governing_rule.approve_permission})`
                    : "None in effect",
                ],
                [
                  "Governing threshold",
                  resolution.governing_rule
                    ? formatThreshold(resolution.governing_rule.threshold_json)
                    : "—",
                ],
                [
                  "Evaluated metric",
                  resolution.evaluated_metrics?.planned_capacity !== undefined
                    ? `planned_capacity = ${resolution.evaluated_metrics.planned_capacity}`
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
                  { header: "Status", cell: (item) => <StatusBadge status={item.rule.status} /> },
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
  const [targetKind, setTargetKind] = useState("CAPACITY_PLAN");
  const [actionCode, setActionCode] = useState("APPROVE");
  const [createPermission, setCreatePermission] = useState("academic_capacity.manage");
  const [approvePermission, setApprovePermission] = useState("academic_capacity.approve");
  const [validityHours, setValidityHours] = useState("72");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [changeReason, setChangeReason] = useState("");
  const [useThreshold, setUseThreshold] = useState(false);
  const [thresholdOp, setThresholdOp] = useState<ThresholdOperator>("GT");
  const [thresholdVal, setThresholdVal] = useState("60");
  const [thresholdUpper, setThresholdUpper] = useState("100");
  const action = useAction();

  const isCapacityWorkflow =
    targetKind.trim().toUpperCase() === "CAPACITY_PLAN" &&
    actionCode.trim().toUpperCase() === "APPROVE";

  async function onSubmit() {
    const hours = Number(validityHours);
    const thresholdPayload =
      isCapacityWorkflow && useThreshold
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
        target_kind: targetKind.trim(),
        action_code: actionCode.trim(),
        create_permission: createPermission.trim(),
        approve_permission: approvePermission.trim(),
        required_steps: 1,
        allow_delegation: false,
        threshold_json: thresholdPayload,
        validity_hours: Number.isFinite(hours) ? hours : 72,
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
        School rules are created as drafts. They cannot weaken or override a mandatory Trust rule
        for the same period. Typed <code>planned_capacity</code> thresholds are supported for{" "}
        <code>CAPACITY_PLAN</code> / <code>APPROVE</code>; multi-step approvals and delegation
        remain unsupported in this release.
      </p>
      <ActionError failure={action.failure} />
      <FormField label="Rule code">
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
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Target kind">
          {(props) => (
            <Input
              {...props}
              value={targetKind}
              onChange={(e) => setTargetKind(e.target.value)}
              maxLength={64}
              required
            />
          )}
        </FormField>
        <FormField label="Action code">
          {(props) => (
            <Input
              {...props}
              value={actionCode}
              onChange={(e) => setActionCode(e.target.value)}
              maxLength={64}
              required
            />
          )}
        </FormField>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Create permission">
          {(props) => (
            <Input
              {...props}
              value={createPermission}
              onChange={(e) => setCreatePermission(e.target.value)}
              maxLength={64}
              required
            />
          )}
        </FormField>
        <FormField label="Approve permission">
          {(props) => (
            <Input
              {...props}
              value={approvePermission}
              onChange={(e) => setApprovePermission(e.target.value)}
              maxLength={64}
              required
            />
          )}
        </FormField>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <FormField label="Validity (hours)">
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
        <FormField label="Effective from (IST)">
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
        <FormField label="Effective to (IST)">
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
      {isCapacityWorkflow && (
        <div className="space-y-3 rounded-control border border-line p-3">
          <Checkbox
            checked={useThreshold}
            onChange={(e) => setUseThreshold(e.target.checked)}
          >
            Apply planned_capacity threshold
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
              <FormField label="Threshold value">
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
                <FormField label="Upper value (inclusive)">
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
      )}
      <FormField label="Change reason">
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
        Retiring preserves historical references. Draft rules or rules that have not yet started are
        withdrawn (CANCELLED).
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
