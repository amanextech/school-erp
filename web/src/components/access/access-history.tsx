"use client";

/** Authorization change history (RBAC-026). Shows what the server recorded and nothing else. */

import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { Button, EmptyState, FormField, Input, Notice, PageHeader, Select } from "@/design-system";
import { listMembers, listRoles, type Member, type Role } from "@/lib/api/organizations";
import { listAuthorizationAudit, type AuthorizationAuditEvent } from "@/lib/api/rbac";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { useChosenSchool } from "../delegations/delegation-center";
import { memberName } from "../delegations/delegation-common";
import { useTrust } from "../trusts/trust-shell";

const PAGE = 25;

const RECORD_TYPES = [
  ["", "All records"],
  ["role", "Roles"],
  ["role_assignment", "Role assignments"],
  ["user_permission_override", "Personal additions and restrictions"],
  ["permission_delegation", "Delegations and acting authority"],
  ["organization_membership", "Memberships"],
  ["approval_request", "Approval requests"],
] as const;

const ACTIONS: Record<string, string> = {
  "role.created": "Role created",
  "role.updated": "Role details or status changed",
  "role.permissions_updated": "Role permissions changed",
  "role.permissions_changed": "Role permissions changed",
  "role.copied": "Role copied",
  "role.copied_from_template": "Role created from a template",
  "role_assignment.created": "Role assigned",
  "role_assignment.revoked": "Role assignment removed",
  "role_assignment.lapsed_closed": "Lapsed role assignment closed",
  "permission_override.granted": "Personal permission set",
  "permission_override.updated": "Personal permission amended",
  "permission_override.revoked": "Personal permission revoked",
  "permission_delegation.general_permission.granted": "Permission delegated",
  "permission_delegation.general_permission.revoked": "Delegation revoked",
  "permission_delegation.acting_authority.granted": "Acting authority arranged",
  "permission_delegation.acting_authority.revoked": "Acting authority ended",
  "permission_delegation.approval_authority.granted": "Approval duty delegated",
  "permission_delegation.approval_authority.revoked": "Approval delegation revoked",
  "membership.created": "Member added",
  "membership.status_changed": "Membership status changed",
  "membership.reinstated": "Membership reinstated",
  "school_staff.removed": "Removed from School",
};

const words = (value: string) => {
  const text = value.replaceAll("_", " ").replaceAll(".", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};
const actionLabel = (code: string) => ACTIONS[code] ?? words(code);

const MEMBER_KEYS = new Set([
  "membership_id",
  "recipient_membership_id",
  "grantor_membership_id",
  "acting_for_membership_id",
]);

const FIELDS: Record<string, string> = {
  membership_id: "Person",
  recipient_membership_id: "Recipient",
  grantor_membership_id: "Given by",
  acting_for_membership_id: "Acting for",
  school_id: "School",
  role_id: "Role",
  permission_code: "Permission",
  resource_id: "Record",
  scope_type: "Scope",
  delegation_kind: "Kind",
  is_continuing: "Continuing",
  ends_at: "Ends",
  starts_at: "Starts",
};

export function AccessHistory() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const { isSchoolWorkspace, schoolId, names: schoolNames, picker } = useChosenSchool(trust.id);
  const [type, setType] = useState("");
  const [member, setMember] = useState("");
  const [role, setRole] = useState("");
  const [doneBy, setDoneBy] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(0);
  const backwards = from !== "" && to !== "" && to < from;
  const reset = (set: (value: string) => void) => (value: string) => {
    set(value);
    setPage(0);
  };

  const choices = useResource(async () => {
    const [members, roles] = await Promise.all([
      can("membership.view", schoolId) ? listMembers(trust.id, schoolId) : null,
      can("role.view", schoolId) ? listRoles(trust.id, schoolId) : null,
    ]);
    return {
      ok: true as const,
      data: {
        members: members?.ok ? members.data : ([] as Member[]),
        roles: roles?.ok ? roles.data : ([] as Role[]),
      },
    };
  }, `history-choices-${trust.id}-${schoolId ?? "all"}`);
  const { members, roles } =
    choices.resource.state === "ready" ? choices.resource.data : { members: [] as Member[], roles: [] as Role[] };

  const data = useResource(
    () =>
      listAuthorizationAudit(trust.id, {
        schoolId,
        subjectType: type || undefined,
        membershipId: member ? Number(member) : undefined,
        roleId: role ? Number(role) : undefined,
        actorUserId: doneBy ? Number(doneBy) : undefined,
        // A period that ends before it starts is not sent; the screen says so instead.
        fromDate: backwards ? undefined : from || undefined,
        toDate: backwards ? undefined : to || undefined,
        limit: PAGE,
        offset: page * PAGE,
      }),
    `history-${trust.id}-${schoolId ?? "all"}-${type}-${member}-${role}-${doneBy}-${from}-${to}-${page}`,
  );

  if (isSchoolWorkspace && schoolId === undefined) {
    return <EmptyState title="School selection unavailable">A single authorized school is required.</EmptyState>;
  }

  const person = (membershipId: unknown) => {
    const found = members.find((m) => m.membership_id === membershipId);
    return found ? memberName(found) : `Member #${String(membershipId)}`;
  };
  const actor = (userId: number | null) => {
    if (userId === null) return "The system";
    const found = members.find((m) => m.user_id === userId);
    return found ? memberName(found) : `User #${userId}`;
  };
  const show = (key: string, value: unknown): string => {
    if (value === null || value === undefined) return "none";
    if (MEMBER_KEYS.has(key)) return person(value);
    if (key === "school_id") return schoolNames.get(value as number) ?? `School #${String(value)}`;
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if ((key === "scope_type" || key === "delegation_kind") && typeof value === "string") return words(value.toLowerCase());
    if (key === "role_id") return roles.find((r) => r.id === value)?.display_name ?? `Role #${String(value)}`;
    if (Array.isArray(value)) return value.length ? value.join(", ") : "none";
    if (typeof value === "object") {
      const change = value as { from?: unknown; to?: unknown };
      if ("from" in change || "to" in change) return `${show(key, change.from)} → ${show(key, change.to)}`;
      return JSON.stringify(value);
    }
    if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}T/.test(value)) return formatDateTime(value);
    return String(value);
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Access history" description="Recorded changes to roles, permissions and delegations. Times are IST." />
      {picker}
      <div className="grid gap-3 sm:grid-cols-3">
        <FormField label="Record type">
          {(props) => (
            <Select {...props} value={type} onChange={(e) => reset(setType)(e.target.value)}>
              {RECORD_TYPES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="Person affected">
          {(props) => (
            <Select {...props} value={member} onChange={(e) => reset(setMember)(e.target.value)}>
              <option value="">Anyone</option>
              {members.map((m) => (
                <option key={m.membership_id} value={m.membership_id}>
                  {memberName(m)}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="Done by">
          {(props) => (
            <Select {...props} value={doneBy} onChange={(e) => reset(setDoneBy)(e.target.value)}>
              <option value="">Anyone</option>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {memberName(m)}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="From date" optional>
          {(props) => <Input {...props} type="date" value={from} onChange={(e) => reset(setFrom)(e.target.value)} />}
        </FormField>
        <FormField label="To date" optional>
          {(props) => <Input {...props} type="date" value={to} onChange={(e) => reset(setTo)(e.target.value)} />}
        </FormField>
        <FormField label="Role">
          {(props) => (
            <Select {...props} value={role} onChange={(e) => reset(setRole)(e.target.value)}>
              <option value="">Any role</option>
              {roles.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.display_name}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      {backwards && (
        <Notice tone="error">The “To date” is before the “From date”, so neither date is applied.</Notice>
      )}
      <ResourceView resource={data.resource} onRetry={data.retry} label="Loading access history">
        {({ items, total }) =>
          items.length === 0 ? (
            <EmptyState title="No recorded changes">Nothing matches these choices.</EmptyState>
          ) : (
            <>
              <ol aria-label="Recorded changes" className="space-y-2">
                {items.map((event: AuthorizationAuditEvent) => (
                  <li key={event.id} className="rounded-card border border-line bg-surface p-3 text-sm [overflow-wrap:anywhere]">
                    <p className="font-medium text-heading">
                      {actionLabel(event.action_code)}
                      {event.outcome !== "SUCCESS" && <> ({event.outcome.toLowerCase()})</>}
                    </p>
                    <p className="text-xs text-secondary">
                      {formatDateTime(event.occurred_at)} · by {actor(event.actor_user_id)} ·{" "}
                      {event.school_id === null
                        ? "Whole Trust"
                        : show("school_id", event.school_id)}{" "}
                      · {words(event.subject_type)} #{event.subject_id}
                    </p>
                    {event.changes_json && (
                      <dl className="mt-2 grid gap-x-3 sm:grid-cols-[12rem_1fr]">
                        {Object.entries(event.changes_json).map(([key, value]) => (
                          <div key={key} className="contents">
                            <dt className="text-secondary">{FIELDS[key] ?? words(key)}</dt>
                            <dd>{show(key, value)}</dd>
                          </div>
                        ))}
                      </dl>
                    )}
                  </li>
                ))}
              </ol>
              <nav aria-label="History pages" className="flex flex-wrap items-center gap-3 text-sm">
                <Button disabled={page === 0} onClick={() => setPage(page - 1)}>
                  Newer
                </Button>
                <span>
                  {page * PAGE + 1}–{page * PAGE + items.length} of {total}
                </span>
                <Button disabled={(page + 1) * PAGE >= total} onClick={() => setPage(page + 1)}>
                  Older
                </Button>
              </nav>
            </>
          )
        }
      </ResourceView>
    </div>
  );
}
