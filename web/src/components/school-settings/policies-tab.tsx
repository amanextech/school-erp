"use client";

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
} from "@/design-system";
import {
  LEGAL_VERIFICATION_STATUSES,
  activatePolicyVersion,
  createPolicyVersion,
  formatPrecedenceTier,
  formatTypedValue,
  listPolicies,
  listPolicyDefinitions,
  resolvePolicy,
  retirePolicyVersion,
  updatePolicyVersion,
  type EffectivePolicy,
  type PolicyDefinition,
  type PolicyVersion,
} from "@/lib/api/policies";
import { formatDate } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

const STATUS_OPTIONS = ["", "DRAFT", "ACTIVE", "RETIRED", "CANCELLED"] as const;
const SCOPE_OPTIONS = [
  { value: "", label: "All applicable scopes" },
  { value: "SCHOOL", label: "School overrides" },
  { value: "TENANT", label: "Inherited Trust policies" },
] as const;

export function PoliciesTab({
  orgId,
  schoolId,
  canManage,
}: {
  orgId: number;
  schoolId: number;
  canManage: boolean;
}) {
  const [policyFilter, setPolicyFilter] = useState("");
  const [scopeFilter, setScopeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<PolicyVersion | null>(null);
  const [retiring, setRetiring] = useState<PolicyVersion | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const action = useAction();

  const definitions = useResource(
    () => listPolicyDefinitions(orgId),
    `policy-definitions-${orgId}-${schoolId}`,
  );
  const versions = useResource(
    () =>
      listPolicies(orgId, {
        schoolId,
        policyCode: policyFilter || undefined,
        scopeType: scopeFilter || undefined,
        status: statusFilter || undefined,
      }),
    `policy-versions-${orgId}-${schoolId}-${policyFilter}-${scopeFilter}-${statusFilter}`,
  );

  // Resolver state
  const [resolveCode, setResolveCode] = useState("");
  const [resolveAsOf, setResolveAsOf] = useState("");
  const [resolved, setResolved] = useState<EffectivePolicy | null>(null);
  const resolveCall = useAction();

  const defList = definitions.resource.state === "ready" ? definitions.resource.data.items : [];
  const defById = new Map(defList.map((d) => [d.id, d]));
  const defByCode = new Map(defList.map((d) => [d.policy_code, d]));
  const overridableDefs = defList.filter(
    (d) => !d.is_system_mandatory && d.allowed_scopes !== "SYSTEM_ONLY" && d.default_overridable,
  );

  async function onResolve(event: FormEvent) {
    event.preventDefault();
    if (!resolveCode) return;
    setResolved(null);
    const result = await resolveCall.run(() =>
      resolvePolicy(orgId, {
        policyCode: resolveCode,
        schoolId,
        asOf: resolveAsOf || undefined,
      }),
    );
    if (result && result.ok) setResolved(result.data);
  }

  async function onActivate(version: PolicyVersion) {
    setFeedback(null);
    const result = await action.run(() =>
      activatePolicyVersion(orgId, version.id, { expected_row_version: version.row_version }),
    );
    if (result && result.ok) {
      setFeedback(`Policy version v${version.version_number} activated.`);
      versions.reload();
    }
  }

  return (
    <div className="space-y-4">
      <Notice>
        <strong>Configuration vs enforcement:</strong> Institutional policies are typed,
        effective-dated, and versioned records with precedence resolution preview. Precedence is:
        system mandatory → verified mandatory legal → mandatory Trust → School override → Trust
        default → system default. Recording or activating a policy here does not automatically
        enforce downstream operational modules until a module consumer integrates with it.
      </Notice>

      {feedback && <Notice tone="success">{feedback}</Notice>}
      <ActionError failure={action.failure} />

      <Section
        title="Policy definitions"
        description="System-registered typed policy definitions available for this institution."
      >
        <ResourceView
          resource={definitions.resource}
          onRetry={definitions.retry}
          label="Loading policy definitions"
        >
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No policy definitions registered">
                No policy definitions are available.
              </EmptyState>
            ) : (
              <DataTable
                label="Policy definitions"
                rows={data.items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Policy",
                    cell: (row) => (
                      <div>
                        <div className="font-medium text-heading">{row.name}</div>
                        <div className="text-xs text-secondary">{row.policy_code}</div>
                      </div>
                    ),
                  },
                  { header: "Category", cell: (row) => row.category, nowrap: true },
                  { header: "Type", cell: (row) => row.value_type, nowrap: true },
                  {
                    header: "Default value",
                    cell: (row) => formatTypedValue(row.default_value_json),
                    nowrap: true,
                  },
                  {
                    header: "Override",
                    cell: (row) =>
                      row.is_system_mandatory || row.allowed_scopes === "SYSTEM_ONLY"
                        ? "System mandatory (locked)"
                        : row.default_overridable
                          ? "School override allowed"
                          : "Trust only",
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>

      <Section
        title="Policy version history"
        description="Historical and active policy versions. Prior versions are preserved and never deleted."
        actions={
          canManage && overridableDefs.length > 0 ? (
            <Button variant="primary" onClick={() => setCreating(true)}>
              New School policy version
            </Button>
          ) : undefined
        }
      >
        <div className="mb-3 flex flex-wrap gap-3">
          <FormField label="Policy">
            {(props) => (
              <Select
                {...props}
                value={policyFilter}
                onChange={(e) => setPolicyFilter(e.target.value)}
              >
                <option value="">All policies</option>
                {defList.map((d) => (
                  <option key={d.policy_code} value={d.policy_code}>
                    {d.name}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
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

        <ResourceView
          resource={versions.resource}
          onRetry={versions.retry}
          label="Loading policy versions"
        >
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No policy versions recorded">
                {policyFilter || scopeFilter || statusFilter
                  ? "No policy versions match the current filters."
                  : "System defaults apply until a Trust policy or School override is recorded."}
              </EmptyState>
            ) : (
              <DataTable
                label="Policy versions"
                rows={data.items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Policy & Version",
                    cell: (row) => {
                      const def = defById.get(row.policy_definition_id);
                      return (
                        <div>
                          <div className="font-medium text-heading">
                            {def?.name ?? `Definition #${row.policy_definition_id}`}
                          </div>
                          <div className="text-xs text-secondary">
                            v{row.version_number} · {def?.policy_code ?? `ID ${row.id}`}
                          </div>
                        </div>
                      );
                    },
                  },
                  {
                    header: "Value",
                    cell: (row) => formatTypedValue(row.value_json),
                    nowrap: true,
                  },
                  {
                    header: "Scope",
                    cell: (row) => (
                      <div className="text-sm">
                        <div className="text-heading">
                          {row.scope_type === "TENANT"
                            ? row.is_mandatory
                              ? "Mandatory Trust"
                              : "Trust (Inherited)"
                            : "School override"}
                        </div>
                        {row.scope_type === "TENANT" && !row.allow_school_override && (
                          <div className="text-xs text-secondary">Override blocked</div>
                        )}
                      </div>
                    ),
                  },
                  {
                    header: "Legal metadata",
                    cell: (row) =>
                      row.legal_jurisdiction || row.legal_verification_status ? (
                        <div className="text-xs text-secondary">
                          <div>{row.legal_jurisdiction ?? "—"}</div>
                          <div>{row.legal_verification_status ?? "—"}</div>
                        </div>
                      ) : (
                        <span className="text-xs text-secondary">—</span>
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
                    header: "Status",
                    cell: (row) => <StatusBadge status={row.status} />,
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
                            <>
                              <Button
                                variant="secondary"
                                onClick={() => setEditing(row)}
                                disabled={action.pending}
                              >
                                Edit
                              </Button>
                              <Button
                                variant="secondary"
                                onClick={() => onActivate(row)}
                                disabled={action.pending}
                              >
                                Activate
                              </Button>
                            </>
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
        title="Resolve effective policy"
        description="Preview which value and precedence tier apply to this School on a given date."
      >
        <form onSubmit={onResolve} className="grid gap-3 sm:grid-cols-3">
          <FormField label="Policy to resolve">
            {(props) => (
              <Select
                {...props}
                value={resolveCode}
                onChange={(e) => setResolveCode(e.target.value)}
                required
              >
                <option value="">Select a policy</option>
                {defList.map((d) => (
                  <option key={d.policy_code} value={d.policy_code}>
                    {d.name} ({d.policy_code})
                  </option>
                ))}
              </Select>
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
          <div className="flex items-end">
            <Button type="submit" variant="primary" disabled={resolveCall.pending || !resolveCode}>
              Resolve policy
            </Button>
          </div>
        </form>
        <div className="mt-3">
          <ActionError failure={resolveCall.failure} />
        </div>
        {resolved && (
          <div className="mt-4">
            <DetailList
              items={[
                ["Policy", defByCode.get(resolved.policy_code)?.name ?? resolved.policy_code],
                ["As of (IST)", formatDate(resolved.as_of)],
                ["Effective value", formatTypedValue(resolved.value_json)],
                ["Precedence source", formatPrecedenceTier(resolved.precedence_tier)],
                ["Overridable by School", resolved.is_overridable ? "Yes" : "No (locked)"],
                [
                  "Source version ID",
                  resolved.policy_version_id !== null
                    ? `#${resolved.policy_version_id}`
                    : "System default",
                ],
              ]}
            />
          </div>
        )}
      </Section>

      {creating && (
        <PolicyVersionDialog
          orgId={orgId}
          schoolId={schoolId}
          definitions={overridableDefs}
          onClose={() => setCreating(false)}
          onSaved={(msg) => {
            setCreating(false);
            setFeedback(msg);
            versions.reload();
          }}
        />
      )}

      {editing && (
        <PolicyVersionDialog
          orgId={orgId}
          schoolId={schoolId}
          definitions={defList}
          existing={editing}
          onClose={() => setEditing(null)}
          onSaved={(msg) => {
            setEditing(null);
            setFeedback(msg);
            versions.reload();
          }}
        />
      )}

      {retiring && (
        <RetirePolicyDialog
          orgId={orgId}
          version={retiring}
          onClose={() => setRetiring(null)}
          onRetired={() => {
            const num = retiring.version_number;
            setRetiring(null);
            setFeedback(`Policy version v${num} retired. History remains preserved.`);
            versions.reload();
          }}
        />
      )}
    </div>
  );
}

function defaultInputForDef(def: PolicyDefinition | undefined): string {
  if (!def) return "";
  const val = def.default_value_json?.value;
  if (val === undefined || val === null) return "";
  return String(val);
}

function parseTypedValue(def: PolicyDefinition, raw: string): { value: unknown } | string {
  if (def.value_type === "BOOLEAN") {
    return { value: raw === "true" };
  }
  if (def.value_type === "INTEGER") {
    const num = Number(raw);
    if (!Number.isInteger(num)) return "Please enter a whole number.";
    return { value: num };
  }
  if (def.value_type === "ENUM" || def.value_type === "STRING") {
    if (!raw.trim()) return "Please provide a value.";
    return { value: raw.trim() };
  }
  try {
    return { value: JSON.parse(raw) };
  } catch {
    return "Please enter a valid JSON object.";
  }
}

function PolicyVersionDialog({
  orgId,
  schoolId,
  definitions,
  existing,
  onClose,
  onSaved,
}: {
  orgId: number;
  schoolId: number;
  definitions: PolicyDefinition[];
  existing?: PolicyVersion;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const initialDef = existing
    ? definitions.find((d) => d.id === existing.policy_definition_id)
    : definitions[0];
  const [policyCode, setPolicyCode] = useState(initialDef?.policy_code ?? "");
  const def = definitions.find((d) => d.policy_code === policyCode) ?? initialDef;

  const [rawValue, setRawValue] = useState(() =>
    existing ? String(existing.value_json?.value ?? "") : defaultInputForDef(initialDef),
  );
  const [effectiveFrom, setEffectiveFrom] = useState(existing?.effective_from ?? "");
  const [effectiveTo, setEffectiveTo] = useState(existing?.effective_to ?? "");
  const [clearEffectiveTo, setClearEffectiveTo] = useState(false);
  const [changeReason, setChangeReason] = useState(existing?.change_reason ?? "");
  const [legalJurisdiction, setLegalJurisdiction] = useState(existing?.legal_jurisdiction ?? "");
  const [legalApplicability, setLegalApplicability] = useState(existing?.legal_applicability ?? "");
  const [legalSourceRef, setLegalSourceRef] = useState(existing?.legal_source_ref ?? "");
  const [legalVerification, setLegalVerification] = useState(
    existing?.legal_verification_status ?? "",
  );
  const [clientError, setClientError] = useState<string | null>(null);
  const action = useAction();

  function onPolicyChange(code: string) {
    setPolicyCode(code);
    const nextDef = definitions.find((d) => d.policy_code === code);
    setRawValue(defaultInputForDef(nextDef));
  }

  async function onSubmit() {
    setClientError(null);
    if (!def) {
      setClientError("Select a policy definition.");
      return;
    }
    const parsed = parseTypedValue(def, rawValue);
    if (typeof parsed === "string") {
      setClientError(parsed);
      return;
    }

    if (existing) {
      const result = await action.run(() =>
        updatePolicyVersion(orgId, existing.id, {
          expected_row_version: existing.row_version,
          value_json: parsed,
          effective_from: effectiveFrom || null,
          effective_to: clearEffectiveTo ? null : effectiveTo || null,
          clear_effective_to: clearEffectiveTo,
          change_reason: changeReason.trim(),
          ...(def.category === "LEGAL"
            ? {
                legal_jurisdiction: legalJurisdiction.trim() || null,
                legal_applicability: legalApplicability.trim() || null,
                legal_source_ref: legalSourceRef.trim() || null,
                legal_verification_status: legalVerification || null,
              }
            : {}),
        }),
      );
      if (result && result.ok) onSaved(`Draft policy version v${existing.version_number} updated.`);
    } else {
      const result = await action.run(() =>
        createPolicyVersion(orgId, {
          policy_code: def.policy_code,
          scope_type: "SCHOOL",
          school_id: schoolId,
          value_json: parsed,
          effective_from: effectiveFrom,
          effective_to: effectiveTo || null,
          change_reason: changeReason.trim(),
          ...(def.category === "LEGAL"
            ? {
                legal_jurisdiction: legalJurisdiction.trim() || null,
                legal_applicability: legalApplicability.trim() || null,
                legal_source_ref: legalSourceRef.trim() || null,
                legal_verification_status: legalVerification || null,
              }
            : {}),
        }),
      );
      if (result && result.ok) {
        onSaved(`Draft School policy version v${result.data.version_number} created.`);
      }
    }
  }

  const allowedValues = (def?.validation_spec_json?.allowed_values as string[] | undefined) ?? [];
  const minVal = def?.validation_spec_json?.min as number | undefined;
  const maxVal = def?.validation_spec_json?.max as number | undefined;

  return (
    <FormDialog
      title={existing ? `Edit draft policy v${existing.version_number}` : "New School policy version"}
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel={existing ? "Save draft" : "Create draft"}
      pending={action.pending}
    >
      <p className="text-sm text-secondary">
        School overrides are created as drafts and apply only after activation, subject to
        mandatory Trust and legal precedence.
      </p>
      {clientError ? (
        <Notice tone="error">{clientError}</Notice>
      ) : (
        <ActionError failure={action.failure} />
      )}
      {!existing && (
        <FormField label="Policy definition">
          {(props) => (
            <Select
              {...props}
              value={policyCode}
              onChange={(e) => onPolicyChange(e.target.value)}
              required
            >
              {definitions.map((d) => (
                <option key={d.policy_code} value={d.policy_code}>
                  {d.name} ({d.policy_code})
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}

      {def && (
        <FormField label={`Value (${def.value_type})`}>
          {(props) =>
            def.value_type === "BOOLEAN" ? (
              <Select
                {...props}
                value={rawValue}
                onChange={(e) => setRawValue(e.target.value)}
                required
              >
                <option value="true">Yes (true)</option>
                <option value="false">No (false)</option>
              </Select>
            ) : def.value_type === "ENUM" ? (
              <Select
                {...props}
                value={rawValue}
                onChange={(e) => setRawValue(e.target.value)}
                required
              >
                {allowedValues.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </Select>
            ) : def.value_type === "INTEGER" ? (
              <Input
                {...props}
                type="number"
                min={minVal}
                max={maxVal}
                value={rawValue}
                onChange={(e) => setRawValue(e.target.value)}
                required
              />
            ) : (
              <Input
                {...props}
                value={rawValue}
                onChange={(e) => setRawValue(e.target.value)}
                required
              />
            )
          }
        </FormField>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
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
              disabled={clearEffectiveTo}
            />
          )}
        </FormField>
      </div>

      {existing && existing.effective_to && (
        <Checkbox
          checked={clearEffectiveTo}
          onChange={(e) => setClearEffectiveTo(e.target.checked)}
        >
          Clear end date (open-ended)
        </Checkbox>
      )}

      {def?.category === "LEGAL" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="Legal jurisdiction">
            {(props) => (
              <Input
                {...props}
                value={legalJurisdiction}
                onChange={(e) => setLegalJurisdiction(e.target.value)}
                maxLength={80}
              />
            )}
          </FormField>
          <FormField label="Verification status">
            {(props) => (
              <Select
                {...props}
                value={legalVerification}
                onChange={(e) => setLegalVerification(e.target.value)}
              >
                <option value="">Not specified</option>
                {LEGAL_VERIFICATION_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Legal applicability">
            {(props) => (
              <Input
                {...props}
                value={legalApplicability}
                onChange={(e) => setLegalApplicability(e.target.value)}
                maxLength={160}
              />
            )}
          </FormField>
          <FormField label="Legal source reference">
            {(props) => (
              <Input
                {...props}
                value={legalSourceRef}
                onChange={(e) => setLegalSourceRef(e.target.value)}
                maxLength={240}
              />
            )}
          </FormField>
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

function RetirePolicyDialog({
  orgId,
  version,
  onClose,
  onRetired,
}: {
  orgId: number;
  version: PolicyVersion;
  onClose: () => void;
  onRetired: () => void;
}) {
  const [reason, setReason] = useState("");
  const action = useAction();

  async function onSubmit() {
    const result = await action.run(() =>
      retirePolicyVersion(orgId, version.id, {
        expected_row_version: version.row_version,
        reason: reason.trim() || null,
      }),
    );
    if (result && result.ok) onRetired();
  }

  return (
    <FormDialog
      title={`Retire policy version v${version.version_number}`}
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel="Retire version"
      danger
      pending={action.pending}
    >
      <p className="text-sm text-secondary">
        Retiring preserves historical references. Draft versions or versions not yet started are
        withdrawn (CANCELLED).
      </p>
      <ActionError failure={action.failure} />
      <FormField label="Reason">
        {(props) => (
          <Textarea
            {...props}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={500}
          />
        )}
      </FormField>
    </FormDialog>
  );
}
