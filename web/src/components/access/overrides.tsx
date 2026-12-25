"use client";

/**
 * Individual permission additions and restrictions (RBAC-012, RBAC-013). Shared roles are
 * never touched; authority, separation of duties and states are the server's.
 */

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { permissionMarks, areaLabel, operationLabel } from "@/components/trusts/role-permissions";
import {
  Badge,
  Button,
  Checkbox,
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
import { listPermissions, type Permission } from "@/lib/api/organizations";
import {
  grantPermissionOverride,
  listPermissionOverrides,
  revokePermissionOverride,
  updatePermissionOverride,
  type PermissionOverride,
  type SodWarning,
} from "@/lib/api/rbac";
import { institutionDayEnd, institutionDayStart, institutionZone } from "@/lib/institution-time";
import { useEntitlements } from "@/lib/entitlements";
import { formatDate } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { ReasonDialog, StateBadge } from "../teaching/shared";

type Effect = "ALLOW" | "DENY";
type SchoolNames = Map<number, string>;

const WORDS = {
  ALLOW: {
    title: "Personal permission additions",
    description: "Extra permissions for this person only. No shared role changes.",
    add: "Add permission",
    empty: "No personal additions",
    saved: "Permission added.",
  },
  DENY: {
    title: "Personal restrictions",
    description:
      "A restriction takes precedence over the same permission from any role, as the server calculates it. Other people holding those roles are not affected.",
    add: "Restrict permission",
    empty: "No personal restrictions",
    saved: "Restriction added.",
  },
};

export function PersonalOverrides({
  organizationId,
  membershipId,
  personName,
  schoolId,
  schools,
  onChanged,
}: {
  organizationId: number;
  membershipId: number;
  personName: string;
  /** Set in a School workspace: only that School can be named. */
  schoolId?: number;
  schools: SchoolNames;
  onChanged: () => void;
}) {
  const { can, membership, me } = useAccess(organizationId);
  const [includeRevoked, setIncludeRevoked] = useState(true);
  const [adding, setAdding] = useState<Effect | null>(null);
  const [amending, setAmending] = useState<PermissionOverride | null>(null);
  const [revoking, setRevoking] = useState<PermissionOverride | null>(null);
  const [message, setMessage] = useState("");
  const [warnings, setWarnings] = useState<SodWarning[]>([]);
  const own = membership?.membership_id === membershipId;
  const canAdd = !own && (can("role.manage", schoolId) || [...schools.keys()].some((id) => can("role.manage", id)));

  const data = useResource(async () => {
    const [overrides, permissions] = await Promise.all([
      listPermissionOverrides(organizationId, membershipId, { schoolId, includeRevoked }),
      listPermissions(organizationId, schoolId),
    ]);
    if (!overrides.ok) return overrides;
    if (!permissions.ok) return permissions;
    return { ok: true as const, data: { items: overrides.data.items, permissions: permissions.data } };
  }, `overrides-${organizationId}-${membershipId}-${schoolId ?? "all"}-${includeRevoked}`);

  const done = (text: string) => {
    setAdding(null);
    setAmending(null);
    setRevoking(null);
    setMessage(text);
    void data.reload();
    onChanged();
  };
  const where = (row: PermissionOverride) =>
    row.school_id === null ? "Whole Trust" : (schools.get(row.school_id) ?? `School ${row.school_id}`);

  return (
    <div className="space-y-6">
      {own && <Notice>You cannot grant or restrict your own individual permissions.</Notice>}
      {message && <Notice tone="success">{message}</Notice>}
      {warnings.map((w) => (
        <Notice key={w.rule_code} tone="warning">
          Advisory separation-of-duties warning: {w.display_name}. The change was saved.
        </Notice>
      ))}
      <Checkbox checked={includeRevoked} onChange={(e) => setIncludeRevoked(e.target.checked)}>
        Include revoked
      </Checkbox>
      <ResourceView resource={data.resource} onRetry={data.retry} label="Loading personal permissions">
        {({ items, permissions }) => {
          const byCode = new Map(permissions.map((p) => [p.code, p]));
          return (
            <>
              {(["ALLOW", "DENY"] as const).map((effect) => {
                const rows = items.filter((row) => row.effect === effect);
                const words = WORDS[effect];
                return (
                  <Section
                    key={effect}
                    title={words.title}
                    description={words.description}
                    actions={canAdd ? <Button onClick={() => setAdding(effect)}>{words.add}</Button> : undefined}
                  >
                    {rows.length === 0 ? (
                      <EmptyState title={words.empty} />
                    ) : (
                      <DataTable
                        label={words.title}
                        cardsBelow="xl"
                        rows={rows}
                        rowKey={(row) => row.id}
                        columns={[
                          {
                            header: "Permission",
                            cell: (row) => <PermissionName code={row.permission_code} permission={byCode.get(row.permission_code)} />,
                          },
                          { header: "Applies to", cell: where },
                          { header: "State", cell: (row) => <StateBadge state={row.effective_state} /> },
                          {
                            header: "Valid",
                            cell: (row) => `${formatDate(row.starts_at)} – ${row.ends_at ? formatDate(row.ends_at) : "No end"}`,
                          },
                          {
                            header: "Reason",
                            cell: (row) => (
                              <span>
                                {row.revocation_reason ?? row.reason ?? "Not shown at School level"}
                                <span className="block text-xs text-secondary">
                                  Authorized by {row.granted_by_user_id === me?.user.id ? "you" : `user #${row.granted_by_user_id}`}
                                </span>
                              </span>
                            ),
                          },
                          {
                            header: "Actions",
                            cell: (row) => {
                              if (own || row.status !== "ACTIVE" || !can("role.manage", row.school_id)) return "—";
                              return (
                                <span className="flex flex-wrap gap-2">
                                  <Button variant="subtle" aria-label={`Amend ${row.permission_code}`} onClick={() => setAmending(row)}>
                                    Amend
                                  </Button>
                                  <Button variant="subtle" aria-label={`Revoke ${row.permission_code}`} onClick={() => setRevoking(row)}>
                                    Revoke
                                  </Button>
                                </span>
                              );
                            },
                          },
                        ]}
                      />
                    )}
                  </Section>
                );
              })}
              {adding && (
                <AddDialog
                  organizationId={organizationId}
                  membershipId={membershipId}
                  personName={personName}
                  effect={adding}
                  schoolId={schoolId}
                  schools={schools}
                  permissions={permissions}
                  onClose={() => setAdding(null)}
                  onDone={(advisory) => {
                    setWarnings(advisory);
                    done(WORDS[adding].saved);
                  }}
                />
              )}
              {amending && (
                <AmendDialog
                  organizationId={organizationId}
                  membershipId={membershipId}
                  row={amending}
                  onClose={() => setAmending(null)}
                  onDone={() => done("Change saved.")}
                  onReload={() => {
                    setAmending(null);
                    void data.reload();
                  }}
                />
              )}
            </>
          );
        }}
      </ResourceView>
      {revoking && (
        <ReasonDialog
          title={revoking.effect === "ALLOW" ? "Revoke this addition?" : "Lift this restriction?"}
          confirmLabel={revoking.effect === "ALLOW" ? "Revoke permission" : "Lift restriction"}
          action={(reason) =>
            revokePermissionOverride(organizationId, membershipId, revoking.id, {
              expected_row_version: revoking.row_version,
              reason,
            })
          }
          onClose={() => setRevoking(null)}
          onDone={(result) => {
            setWarnings(result.advisory_sod_warnings ?? []);
            done(revoking.effect === "ALLOW" ? "Addition revoked." : "Restriction lifted.");
          }}
        >
          {revoking.effect === "ALLOW"
            ? `${personName} loses this addition. The same permission from a role or another source stays.`
            : `${personName}’s other sources of this permission apply again.`}
        </ReasonDialog>
      )}
    </div>
  );
}

function PermissionName({ code, permission }: { code: string; permission?: Permission }) {
  if (!permission) return <span>{code}</span>;
  return (
    <span>
      {permission.description}
      <span className="block text-xs text-secondary">
        {areaLabel(permission.resource)} · {operationLabel(permission.action)} · {code}
      </span>
      <span className="flex flex-wrap gap-1">
        {permissionMarks(permission).map((mark) => (
          <Badge key={mark.label} tone={mark.tone}>
            {mark.label}
          </Badge>
        ))}
      </span>
    </span>
  );
}

function AddDialog({
  organizationId,
  membershipId,
  personName,
  effect,
  schoolId,
  schools,
  permissions,
  onDone,
  onClose,
}: {
  organizationId: number;
  membershipId: number;
  personName: string;
  effect: Effect;
  schoolId?: number;
  schools: SchoolNames;
  permissions: Permission[];
  onDone: (warnings: SodWarning[]) => void;
  onClose: () => void;
}) {
  const { can, holds } = useAccess(organizationId);
  const [scope, setScope] = useState(schoolId ? String(schoolId) : can("role.manage") ? "" : String([...schools.keys()][0] ?? ""));
  const [search, setSearch] = useState("");
  const [code, setCode] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState("");
  const { pending, failure, run } = useAction();
  const school = scope ? Number(scope) : undefined;
  const { getModule } = useEntitlements(organizationId, school);

  // An addition may only carry what the administrator holds; restrictions may name any permission.
  const blocked = (p: Permission) => {
    if (school !== undefined && !p.school_applicable) return "whole Trust only";
    if (effect === "ALLOW" && p.protected_governance) return "protected";
    if (effect === "ALLOW" && getModule(p.module_code)?.write_allowed === false)
      return "module not available in this subscription";
    if (effect === "ALLOW" && !holds([p.code], school)) return "you don’t hold it";
    return "";
  };
  const term = search.trim().toLowerCase();
  const choices = permissions.filter(
    (p) => p.code === code || !term || `${p.code} ${p.description} ${areaLabel(p.resource)}`.toLowerCase().includes(term),
  );
  const chosen = permissions.find((p) => p.code === code);

  async function submit() {
    const missing =
      (!chosen && "Choose a permission.") ||
      (!reason.trim() && "Give a reason.") ||
      (from && to && to < from && "The last day must not be before the first.") ||
      "";
    setProblem(missing);
    if (missing) return;
    const result = await run(async () => {
      const zone = await institutionZone(organizationId, school);
      return grantPermissionOverride(organizationId, membershipId, {
        permission_code: code,
        effect,
        scope_type: school === undefined ? "TENANT" : "SCHOOL",
        school_id: school ?? null,
        reason: reason.trim(),
        starts_at: from ? institutionDayStart(from, zone) : null,
        ends_at: to ? institutionDayEnd(to, zone) : null,
      });
    });
    if (result?.ok) onDone(result.data.advisory_sod_warnings ?? []);
  }

  return (
    <FormDialog
      title={effect === "ALLOW" ? "Add a personal permission" : "Restrict a permission"}
      submitLabel={effect === "ALLOW" ? "Grant permission" : "Apply restriction"}
      danger={effect === "DENY"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        This affects <strong>{personName}</strong> only.
      </p>
      <FormField label="Applies to">
        {(props) => (
          <Select {...props} value={scope} disabled={schoolId !== undefined} onChange={(e) => setScope(e.target.value)}>
            {can("role.manage") && schoolId === undefined && <option value="">Whole Trust</option>}
            {[...schools].map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Find a permission" optional>
        {(props) => <Input {...props} type="search" value={search} onChange={(e) => setSearch(e.target.value)} />}
      </FormField>
      <FormField label="Permission">
        {(props) => (
          <Select {...props} value={code} onChange={(e) => setCode(e.target.value)}>
            <option value="">Choose a permission ({choices.length})</option>
            {choices.map((p) => (
              <option key={p.code} value={p.code} disabled={!!blocked(p)}>
                {areaLabel(p.resource)}: {p.description}
                {blocked(p) ? ` — ${blocked(p)}` : ""}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      {chosen && (
        <Notice tone={chosen.sensitive_data ? "warning" : "info"}>
          <PermissionName code={chosen.code} permission={chosen} />
        </Notice>
      )}
      <FormField label="First day" optional hint="Empty: now.">
        {(props) => <Input {...props} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
      </FormField>
      <FormField label="Last day" optional hint="Empty: no end date.">
        {(props) => <Input {...props} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
      </FormField>
      <FormField label="Reason">
        {(props) => <Textarea {...props} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      {problem && <Notice tone="error">{problem}</Notice>}
      <ActionError failure={failure} />
    </FormDialog>
  );
}

function AmendDialog({
  organizationId,
  membershipId,
  row,
  onDone,
  onClose,
  onReload,
}: {
  organizationId: number;
  membershipId: number;
  row: PermissionOverride;
  onDone: () => void;
  onClose: () => void;
  onReload: () => void;
}) {
  const [to, setTo] = useState("");
  const [reason, setReason] = useState(row.reason ?? "");
  const { pending, failure, run } = useAction();

  async function submit() {
    const result = await run(async () =>
      updatePermissionOverride(organizationId, membershipId, row.id, {
        expected_row_version: row.row_version,
        reason: reason.trim() || null,
        ends_at: to ? institutionDayEnd(to, await institutionZone(organizationId, row.school_id)) : null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Amend ${row.permission_code}`} submitLabel="Save change" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="New last day" optional hint={`Empty: keep ${row.ends_at ? formatDate(row.ends_at) : "no end date"}.`}>
        {(props) => <Input {...props} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
      </FormField>
      <FormField label="Reason">
        {(props) => <Textarea {...props} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} onReload={onReload} />
    </FormDialog>
  );
}
