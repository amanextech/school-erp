"use client";

/**
 * Delegated permissions and acting authority (RBAC-016..020, RBAC-029). Eligibility, ceilings,
 * lifecycle states and what is authorized now are all the server's; nothing is decided here.
 */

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
import { listGoverningPrincipals, listMembers, listPermissions, type Member, type Permission } from "@/lib/api/organizations";
import {
  explainEffectiveAccess,
  grantActingAuthority,
  grantDelegation,
  listActingAuthority,
  listDelegations,
  revokeActingAuthority,
  revokeDelegation,
  type Delegation,
  type EffectiveAccess,
  type SodWarning,
} from "@/lib/api/rbac";
import { useEntitlements } from "@/lib/entitlements";
import { formatDateTime, todayAtInstitution } from "@/lib/format";
import { institutionDayEnd, institutionDayStart, institutionZone } from "@/lib/institution-time";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { areaLabel } from "../trusts/role-permissions";
import {
  DelegationState,
  RevokeDelegationDialog,
  memberName,
  memberNames,
} from "./delegation-common";
import { RECORD_SCOPE_LABELS, loadScopeRecords, type RecordScope, type ScopeRecord } from "./record-scopes";

export type AuthorityKind = "GENERAL" | "ACTING";

const FILTERS = [
  ["", "All states"],
  ["SCHEDULED", "Scheduled"],
  ["ACTIVE", "Active"],
  ["EXPIRED", "Expired"],
  ["REVOKED", "Revoked"],
  ["INEFFECTIVE", "Not in effect"],
  ["UNVERIFIED_TIME", "Cannot be verified"],
] as const;

interface After {
  holder: string;
  permission: string;
  answer: EffectiveAccess | null;
}

export function DelegatedAuthority({
  organizationId,
  kind,
  schoolId,
  schoolName,
}: {
  organizationId: number;
  kind: AuthorityKind;
  /** Undefined for the whole-Trust view (general delegations only). */
  schoolId?: number;
  schoolName?: string;
}) {
  const acting = kind === "ACTING";
  const { can, me, membership } = useAccess(organizationId);
  const [filter, setFilter] = useState("");
  const [granting, setGranting] = useState(false);
  const [revoking, setRevoking] = useState<Delegation | null>(null);
  const [message, setMessage] = useState("");
  const [warnings, setWarnings] = useState<SodWarning[]>([]);
  const [after, setAfter] = useState<After | null>(null);
  const key = `${organizationId}-${kind}-${schoolId ?? "trust"}`;

  const list = useResource(
    () =>
      acting
        ? listActingAuthority(organizationId, schoolId!, { includeRevoked: true })
        : listDelegations(organizationId, { schoolId, includeRevoked: true }),
    `delegated-${key}`,
  );
  const context = useResource(async () => {
    const nobody = { ok: true as const, data: [] as Member[] };
    const [members, everyone, permissions, principals] = await Promise.all([
      can("membership.view", schoolId) ? listMembers(organizationId, schoolId) : nobody,
      // Someone outside the School may have given or received it: name them when we may.
      schoolId !== undefined && can("membership.view") ? listMembers(organizationId) : nobody,
      listPermissions(organizationId, schoolId),
      acting ? listGoverningPrincipals(organizationId, schoolId!) : null,
    ]);
    if (!members.ok) return members;
    if (!permissions.ok) return permissions;
    return {
      ok: true as const,
      data: {
        members: members.data,
        everyone: everyone.ok ? everyone.data : [],
        permissions: permissions.data,
        principals: principals?.ok ? principals.data.map((p) => p.membership_id) : [],
      },
    };
  }, `delegated-context-${key}`);

  // Names for the records that existing rows are limited to, where this person may list them.
  const limits =
    list.resource.state === "ready" && schoolId !== undefined
      ? [...new Set(list.resource.data.items.flatMap((r) => (r.resource_id !== null ? [r.scope_type as RecordScope] : [])))].sort()
      : [];
  const records = useResource(async () => {
    const found = await Promise.all(limits.map((scope) => loadScopeRecords(organizationId, schoolId!, scope)));
    return {
      ok: true as const,
      data: new Map<string, string>(
        found.flatMap((result, i) => (result.ok ? result.data.map((r) => [`${limits[i]}-${r.id}`, r.name] as const) : [])),
      ),
    };
  }, `delegated-records-${key}-${limits.join()}`);
  const recordName = (row: Delegation) =>
    row.resource_id === null
      ? null
      : `${RECORD_SCOPE_LABELS[row.scope_type as RecordScope]}: ${
          (records.resource.state === "ready" && records.resource.data.get(`${row.scope_type}-${row.resource_id}`)) ||
          `record ${row.resource_id}`
        }`;

  const ready = context.resource.state === "ready" ? context.resource.data : null;
  const known = memberNames([...(ready?.everyone ?? []), ...(ready?.members ?? [])]);
  const name = (id: number) => (id === membership?.membership_id ? "You" : known(id));
  const describe = (code: string) => ready?.permissions.find((p) => p.code === code)?.description ?? code;
  const mayGrant = can("role.assign", schoolId);
  const principal = ready?.principals.length === 1 ? ready.principals[0] : undefined;
  const title = acting ? "Acting authority" : "Delegated permissions";

  /** What the server says the person can do now, so overlapping sources are not mistaken for this one. */
  async function check(row: { recipient_membership_id: number; permission_code: string; school_id: number | null }) {
    const answer = await explainEffectiveAccess(organizationId, row.recipient_membership_id, {
      permission: row.permission_code,
      schoolId: row.school_id ?? undefined,
    });
    setAfter({
      holder: name(row.recipient_membership_id),
      permission: describe(row.permission_code),
      answer: answer.ok ? answer.data : null,
    });
  }

  function changed(text: string) {
    setGranting(false);
    setRevoking(null);
    setMessage(text);
    void list.reload();
  }

  return (
    <div className="space-y-4">
      <Notice>
        {acting
          ? "Acting authority lets a colleague carry out named responsibilities of the Principal for a fixed period. It does not appoint a Principal, and protected Principal and approval responsibilities are not included."
          : "A delegation gives one permission to one colleague. It can always be revoked, and approval decisions are delegated separately under Approval delegation."}
      </Notice>
      {message && <Notice tone="success">{message}</Notice>}
      {warnings.map((w) => (
        <Notice key={w.rule_code} tone="warning">
          Advisory separation-of-duties warning: {w.display_name}. The change was saved.
        </Notice>
      ))}
      {after && <AfterNotice after={after} />}
      {acting && ready && !principal && (
        <Notice tone="warning">
          No single governing Principal is in force for this School, so nobody can act for one. The Principal is appointed
          through the Trust’s appointment process.
        </Notice>
      )}
      <Section
        title={title}
        description={`${schoolName ?? "Whole Trust"}. Dates and times are IST.`}
        actions={
          mayGrant && ready && (!acting || principal) ? (
            <Button variant="primary" onClick={() => setGranting(true)}>
              {acting ? "Arrange acting authority" : "Delegate permission"}
            </Button>
          ) : undefined
        }
      >
        <div className="max-w-xs">
          <FormField label="State">
            {(props) => (
              <Select {...props} value={filter} onChange={(e) => setFilter(e.target.value)}>
                {FILTERS.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
        <ResourceView resource={list.resource} onRetry={list.retry} label={`Loading ${title.toLowerCase()}`}>
          {({ items }) => {
            const rows = items.filter((row) => !filter || row.effective_state === filter);
            return rows.length === 0 ? (
              <EmptyState title={filter ? "Nothing in this state" : "Nothing delegated"}>
                {filter ? "Choose another state." : "No authority has been delegated here."}
              </EmptyState>
            ) : (
              <DataTable
                label={title}
                cardsBelow="xl"
                rows={rows}
                rowKey={(row) => row.id}
                columns={[
                  { header: "Colleague", cell: (row) => <span className="font-medium text-heading">{name(row.recipient_membership_id)}</span> },
                  {
                    header: "Permission",
                    cell: (row) => (
                      <span>
                        {describe(row.permission_code)}
                        <span className="block text-xs text-secondary">
                          {row.school_id === null ? "Whole Trust" : (schoolName ?? `School ${row.school_id}`)} ·{" "}
                          {recordName(row) && `${recordName(row)} · `}
                          {row.permission_code}
                        </span>
                      </span>
                    ),
                  },
                  {
                    header: acting ? "Acting for" : "Given by",
                    cell: (row) => name((acting ? row.acting_for_membership_id : row.grantor_membership_id) ?? 0),
                  },
                  {
                    header: "Period",
                    cell: (row) => (
                      <span className="text-sm">
                        <Badge tone={row.is_continuing ? "amber" : "blue"}>
                          {row.is_continuing ? "Continuing" : "Temporary"}
                        </Badge>
                        <span className="mt-1 block">
                          {formatDateTime(row.starts_at)} to{" "}
                          {row.ends_at ? formatDateTime(row.ends_at) : "no fixed end date"}
                        </span>
                      </span>
                    ),
                  },
                  { header: "Reason", cell: (row) => <span className="text-sm">{row.reason}</span> },
                  { header: "State", cell: (row) => <DelegationState delegation={row} /> },
                  {
                    header: "Action",
                    cell: (row) => (
                      <span className="flex flex-wrap gap-2">
                        <Button
                          variant="subtle"
                          aria-label={`Check what ${name(row.recipient_membership_id)} can do: ${row.permission_code}`}
                          onClick={() => void check(row)}
                        >
                          Check access
                        </Button>
                        {row.can_revoke === true && row.effective_state !== "EXPIRED" && (
                          <Button
                            variant="subtle"
                            aria-label={`${row.effective_state === "SCHEDULED" ? "Cancel" : "Revoke"} ${row.permission_code} for ${name(row.recipient_membership_id)}`}
                            onClick={() => setRevoking(row)}
                          >
                            {row.effective_state === "SCHEDULED" ? "Cancel" : "Revoke"}
                          </Button>
                        )}
                      </span>
                    ),
                  },
                ]}
              />
            );
          }}
        </ResourceView>
      </Section>

      {granting && ready && (
        <GrantDialog
          organizationId={organizationId}
          acting={acting}
          schoolId={schoolId}
          schoolName={schoolName}
          principal={principal}
          principalName={principal === undefined ? "" : name(principal)}
          colleagues={ready.members.filter(
            (m) =>
              m.user_id !== me?.user.id &&
              m.membership_id !== principal &&
              m.membership_status === "ACTIVE" &&
              m.account_status === "ACTIVE",
          )}
          permissions={ready.permissions}
          onClose={() => setGranting(false)}
          onDone={(row, advisory) => {
            setWarnings(advisory);
            changed(`${describe(row.permission_code)} delegated to ${name(row.recipient_membership_id)}.`);
            void check(row);
          }}
        />
      )}
      {revoking && (
        <RevokeDelegationDialog
          delegation={revoking}
          holder={name(revoking.recipient_membership_id)}
          effect={`This delegation of “${describe(revoking.permission_code)}” ends at once. The same permission held through a role, personal addition or another delegation stays. The record is kept.`}
          revoke={(expected_row_version, reason) =>
            acting
              ? revokeActingAuthority(organizationId, schoolId!, revoking.id, { expected_row_version, reason })
              : revokeDelegation(organizationId, revoking.id, { expected_row_version, reason })
          }
          onClose={() => setRevoking(null)}
          onDone={() => {
            setWarnings([]);
            changed("Delegation ended.");
            void check(revoking);
          }}
          onConflict={() => void list.reload()}
        />
      )}
    </div>
  );
}

function AfterNotice({ after }: { after: After }) {
  const { holder, permission, answer } = after;
  if (!answer) {
    return <Notice tone="warning">The server did not return {holder}’s current access. Open their record to check it.</Notice>;
  }
  const count = (n: number, one: string) => (n ? [`${n} ${one}${n > 1 ? "s" : ""}`] : []);
  const sources = [
    ...count(answer.role_sources.length, "role"),
    ...count(answer.allow_overrides.length, "personal addition"),
    ...count(answer.delegations.length, "delegation"),
  ].join(", ");
  return (
    <Notice tone={answer.allowed ? "warning" : "info"}>
      {answer.allowed
        ? `${holder} currently holds “${permission}” through: ${sources || "another source"}.`
        : `${holder} does not currently hold “${permission}”.`}
    </Notice>
  );
}

function GrantDialog({
  organizationId,
  acting,
  schoolId,
  schoolName,
  principal,
  principalName,
  colleagues,
  permissions,
  onClose,
  onDone,
}: {
  organizationId: number;
  acting: boolean;
  schoolId?: number;
  schoolName?: string;
  principal?: number;
  principalName: string;
  colleagues: Member[];
  permissions: Permission[];
  onClose: () => void;
  onDone: (row: Delegation, warnings: SodWarning[]) => void;
}) {
  const { holds } = useAccess(organizationId);
  const { getModule } = useEntitlements(organizationId, schoolId);
  const today = todayAtInstitution();
  const [recipient, setRecipient] = useState("");
  const [code, setCode] = useState("");
  const [duration, setDuration] = useState<"TEMPORARY" | "CONTINUING">("TEMPORARY");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [limit, setLimit] = useState<"" | RecordScope>("");
  const [record, setRecord] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const action = useAction();
  // Only the record scopes the server enforces for the chosen permission, and only inside one School.
  const scopes = schoolId === undefined ? [] : (permissions.find((p) => p.code === code)?.resource_scopes ?? []);
  const scope = limit && scopes.includes(limit) ? limit : "";
  const choices = useResource(
    () =>
      scope
        ? loadScopeRecords(organizationId, schoolId!, scope)
        : Promise.resolve({ ok: true as const, data: [] as ScopeRecord[] }),
    `delegate-scope-${organizationId}-${schoolId}-${scope}`,
  );
  const continuing = !acting && duration === "CONTINUING";

  // Choices the server is certain to refuse are explained; everything else it decides.
  const offered = permissions.filter((p) =>
    acting ? p.acting_authority_eligible : p.general_delegation !== "PROHIBITED" && !p.governed_approval,
  );
  const unavailable = (p: Permission) => getModule(p.module_code)?.write_allowed === false;
  const blocked = (p: Permission) => {
    if (schoolId !== undefined && !p.school_applicable) return "whole Trust only";
    if (unavailable(p)) return "module not available in this subscription";
    if (!acting && !holds([p.code], schoolId)) return "you don’t hold it";
    return "";
  };

  async function submit() {
    const found: Record<string, string> = {};
    if (!recipient) found.recipient = "Choose a colleague.";
    if (!code) found.code = "Choose the responsibility.";
    if (!from) found.from = "Choose the first day.";
    else if (from < today) found.from = "The first day cannot be in the past.";
    if (!continuing && !to) found.to = "Choose the last day.";
    else if (!continuing && to < from) found.to = "The last day cannot be before the first.";
    if (!reason.trim()) found.reason = "Say why this is needed.";
    if (scope && !record) found.record = `Choose the ${RECORD_SCOPE_LABELS[scope].toLowerCase()}.`;
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const result = await action.run(async () => {
      const zone = await institutionZone(organizationId, schoolId);
      const common = {
        recipient_membership_id: Number(recipient),
        permission_code: code,
        reason: reason.trim(),
        // Starting today means now; a later date starts at the beginning of that day.
        starts_at: from === today ? null : institutionDayStart(from, zone),
      };
      return acting
        ? grantActingAuthority(organizationId, schoolId!, {
            ...common,
            acting_for_membership_id: principal!,
            scope_type: scope || "SCHOOL",
            resource_id: scope ? Number(record) : null,
            ends_at: institutionDayEnd(to, zone),
          })
        : grantDelegation(organizationId, {
            ...common,
            scope_type: schoolId === undefined ? "TENANT" : scope || "SCHOOL",
            school_id: schoolId ?? null,
            resource_id: scope ? Number(record) : null,
            ends_at: continuing ? null : institutionDayEnd(to, zone),
            is_continuing: continuing,
          });
    });
    if (result?.ok) onDone(result.data, result.data.advisory_sod_warnings ?? []);
  }

  return (
    <FormDialog
      title={acting ? "Arrange acting authority" : "Delegate permission"}
      submitLabel={acting ? "Arrange" : "Delegate"}
      pending={action.pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        Applies to <strong>{schoolName ?? "the whole Trust"}</strong>
        {acting && (
          <>
            , acting for <strong>{principalName}</strong>
          </>
        )}
        .
      </p>
      <ActionError failure={action.failure} forbidden="You do not have permission to delegate this." />
      <FormField label="Colleague" error={errors.recipient}>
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
      <FormField label="Responsibility" error={errors.code} hint="One permission for each delegation.">
        {(props) => (
          <Select {...props} value={code} onChange={(e) => setCode(e.target.value)}>
            <option value="">Choose…</option>
            {offered.map((p) => (
              <option key={p.code} value={p.code} disabled={!!blocked(p)}>
                {areaLabel(p.resource)}: {p.description}
                {blocked(p) ? ` — ${blocked(p)}` : ""}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      {scopes.length > 0 && (
        <FormField label="Applies within" hint="The whole School unless narrowed to one record.">
          {(props) => (
            <Select
              {...props}
              value={scope}
              onChange={(e) => {
                setLimit(e.target.value as "" | RecordScope);
                setRecord("");
              }}
            >
              <option value="">Whole School</option>
              {scopes.map((s) => (
                <option key={s} value={s}>
                  One {RECORD_SCOPE_LABELS[s].toLowerCase()}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      {scope && (
        <ResourceView resource={choices.resource} onRetry={choices.retry} label="Loading records">
          {(items) => (
            <FormField label={RECORD_SCOPE_LABELS[scope]} error={errors.record}>
              {(props) => (
                <Select {...props} value={record} onChange={(e) => setRecord(e.target.value)}>
                  <option value="">Choose…</option>
                  {items
                    .filter((r) => r.open)
                    .map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                </Select>
              )}
            </FormField>
          )}
        </ResourceView>
      )}
      {!acting && (
        <FormField label="Duration">
          {(props) => (
            <Select {...props} value={duration} onChange={(e) => setDuration(e.target.value as typeof duration)}>
              <option value="TEMPORARY">Temporary, until a last day</option>
              <option value="CONTINUING">Continuing, no fixed end date</option>
            </Select>
          )}
        </FormField>
      )}
      {continuing && (
        <Notice>
          This has no fixed end date. It is not permanent: it can be revoked at any time and lapses if the authority it
          comes from ends.
        </Notice>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="First day" error={errors.from}>
          {(props) => <Input {...props} type="date" min={today} value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        {!continuing && (
          <FormField label="Last day" error={errors.to} hint="Ends at the close of this day (IST).">
            {(props) => <Input {...props} type="date" min={from || today} value={to} onChange={(e) => setTo(e.target.value)} />}
          </FormField>
        )}
      </div>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
    </FormDialog>
  );
}
