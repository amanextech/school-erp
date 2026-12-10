"use client";

import { useRef, useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  Checkbox,
  DataTable,
  EmptyState,
  FieldGroup,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  StatusBadge,
  Textarea,
} from "@/design-system";
import {
  authorizeSupportGrant,
  listSupportGrants,
  pageSchools,
  revokeSupportGrant,
  type School,
  type ScopeType,
  type SupportGrant,
} from "@/lib/api/organizations";
import { formatDateTime, isPast } from "@/lib/format";
import { newKey } from "@/lib/organization";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { useTrust } from "./trust-shell";

/**
 * What a customer may let the vendor's support staff do. This only narrows the choices
 * to what the server will accept; the server validates every grant again, and a person
 * can never grant more than they hold themselves.
 */
const GRANTABLE: Record<string, string> = {
  "organization.view": "View the organization",
  "school.view": "View schools",
  "school.manage": "Change a school’s names and contact details",
  "campus.view": "View campuses",
  "campus.manage": "Add and change campuses",
  "campus_assignment.manage": "Assign and end campus use",
  "role.view": "View roles and who holds them",
};
const SCHOOL_LEVEL = ["organization.view", "school.view", "school.manage", "role.view"];
const MAX_DAYS = 7;
const DURATIONS: [hours: number, label: string][] = [
  [1, "1 hour"],
  [4, "4 hours"],
  [24, "1 day"],
  [72, "3 days"],
  [168, "7 days"],
];

/** The end time, `hours` from now. */
const endsIn = (hours: number) => new Date(Date.now() + hours * 3_600_000).toISOString();

const effective = (grant: SupportGrant) =>
  grant.status === "ACTIVE" && isPast(grant.expires_at) ? "EXPIRED" : grant.status;

export function SupportAccess() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const { resource, reload, retry } = useResource(
    () => listSupportGrants(trust.id),
    `support-${trust.id}`,
  );
  const [revoking, setRevoking] = useState<SupportGrant | null>(null);
  const [made, setMade] = useState(false);

  return (
    <div className="space-y-6">
      <Notice>
        Support access lets the vendor’s support staff look at, or repair, part of your records
        for a limited time. Nothing is shared unless someone here grants it. You choose what, for
        whom and until when, and you can withdraw it at any moment.
      </Notice>
      {made && <Notice tone="success">Support access was authorized.</Notice>}
      {can("support_grant.authorize") && (
        <Authorize
          key={String(made)}
          onDone={() => {
            setMade(true);
            void reload();
          }}
        />
      )}
      <Section title="Support access given">
        <ResourceView resource={resource} onRetry={retry} label="Loading support access">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState title="No support access has been given">
                Support staff cannot see your records.
              </EmptyState>
            ) : (
              <DataTable
                label="Support access"
                rows={items}
                rowKey={(grant) => grant.id}
                columns={[
                  {
                    header: "Access",
                    cell: (grant) => (
                      <>
                        <span className="block text-primary">{grant.reason}</span>
                        <span className="block text-xs text-secondary">
                          {grant.scope_type === "SCHOOL" ? `School ${grant.school_id}` : "Whole organization"} ·{" "}
                          {grant.actions.map((a) => GRANTABLE[a] ?? a).join(", ")}
                        </span>
                      </>
                    ),
                  },
                  { header: "Support person", cell: (grant) => `#${grant.operator_id}`, nowrap: true },
                  { header: "Until", cell: (grant) => formatDateTime(grant.expires_at), nowrap: true },
                  { header: "Status", cell: (grant) => <StatusBadge status={effective(grant)} /> },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (grant) =>
                      can("support_grant.authorize") && effective(grant) === "ACTIVE" ? (
                        <Button variant="subtle" onClick={() => setRevoking(grant)}>
                          Withdraw
                        </Button>
                      ) : null,
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>
      {revoking && (
        <ConfirmDialog
          title="Withdraw support access?"
          confirmLabel="Withdraw access"
          danger
          forbidden="You do not have permission to withdraw support access."
          action={() => revokeSupportGrant(trust.id, revoking.id)}
          onClose={() => setRevoking(null)}
          onDone={() => {
            setRevoking(null);
            void reload();
          }}
        >
          Support person #{revoking.operator_id} will lose this access immediately. Work they
          already did stays in the audit history.
        </ConfirmDialog>
      )}
    </div>
  );
}

function Authorize({ onDone }: { onDone: () => void }) {
  const { trust } = useTrust();
  const { me, membership } = useAccess(trust.id);
  const [operator, setOperator] = useState("");
  const [reason, setReason] = useState("");
  const [scope, setScope] = useState<ScopeType>("TENANT");
  const [schoolId, setSchoolId] = useState("");
  const [hours, setHours] = useState(4);
  const [chosen, setChosen] = useState<string[]>([]);
  const [errors, setErrors] = useState<Record<string, string | undefined>>({});
  const { pending, failure, run } = useAction();
  // The same details keep the same key, so a retry cannot create a second grant.
  const attempt = useRef<{
    key: string;
    details: string;
    body: Parameters<typeof authorizeSupportGrant>[1];
  } | null>(null);
  const schools = useResource(
    async () => {
      const result = await pageSchools(trust.id, 100, 0);
      return result.ok ? { ok: true as const, data: result.data.items } : result;
    },
    `support-schools-${trust.id}`,
  );

  // Only what this person holds themselves, and only what the server allows to be granted.
  const held = membership?.tenant_permissions ?? [];
  const options = Object.keys(GRANTABLE).filter(
    (code) => held.includes(code) && (scope === "TENANT" || SCHOOL_LEVEL.includes(code)),
  );
  const selected = chosen.filter((code) => options.includes(code));

  async function submit() {
    const operatorId = Number(operator);
    const problems: Record<string, string | undefined> = {
      operator: Number.isSafeInteger(operatorId) && operatorId > 0 ? undefined : "Enter the support person’s number.",
      reason: reason.trim() ? undefined : "Say why support needs access.",
      actions: selected.length ? undefined : "Choose at least one thing support may do.",
      school: scope === "SCHOOL" && !schoolId ? "Choose the school." : undefined,
    };
    if (me && operatorId === me.user.id) problems.operator = "You cannot grant access to yourself.";
    setErrors(problems);
    if (Object.values(problems).some(Boolean)) return;

    const body = {
      operator_user_id: operatorId,
      reason: reason.trim(),
      actions: selected,
      scope_type: scope,
      school_id: scope === "SCHOOL" ? Number(schoolId) : null,
      expires_at: endsIn(hours),
    };
    // The server compares the whole request, end time included, so a retry of the same
    // choices must send exactly the same body under the same key.
    const details = JSON.stringify({ ...body, expires_at: undefined });
    if (attempt.current?.details !== details) attempt.current = { key: newKey(), details, body };
    const { key, body: sent } = attempt.current;
    const result = await run(() => authorizeSupportGrant(trust.id, sent, key));
    if (result?.ok) {
      attempt.current = null;
      onDone();
    }
  }

  return (
    <Section title="Give support access" description="Access ends by itself at the time you choose (at most 7 days).">
      <form
        noValidate
        className="on-surface space-y-4 rounded-card border border-line bg-surface p-4 shadow-soft"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <FormField label="Support person’s number" error={errors.operator} hint="Support staff tell you this number when they ask for access.">
          {(props) => <Input {...props} inputMode="numeric" value={operator} onChange={(e) => setOperator(e.target.value.replace(/\D/g, ""))} />}
        </FormField>
        <FormField label="Why is access needed?" error={errors.reason} hint="Kept in the audit history. Do not include personal data.">
          {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
        </FormField>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Covers">
            {(props) => (
              <Select {...props} value={scope} onChange={(e) => setScope(e.target.value as ScopeType)}>
                <option value="TENANT">The whole organization</option>
                <option value="SCHOOL">One school</option>
              </Select>
            )}
          </FormField>
          {scope === "SCHOOL" && (
            <FormField label="School" error={errors.school}>
              {(props) => (
                <Select {...props} value={schoolId} onChange={(e) => setSchoolId(e.target.value)}>
                  <option value="">Choose a school</option>
                  {(schools.resource.state === "ready" ? schools.resource.data : []).map((school: School) => (
                    <option key={school.id} value={school.id}>
                      {school.display_name}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          )}
          <FormField label="Access lasts">
            {(props) => (
              <Select {...props} value={hours} onChange={(e) => setHours(Number(e.target.value))}>
                {DURATIONS.filter(([h]) => h <= MAX_DAYS * 24).map(([h, label]) => (
                  <option key={h} value={h}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
        <FieldGroup legend="Support may">
          {options.length === 0 ? (
            <p className="text-sm text-secondary">
              You do not hold any permission that can be shared with support.
            </p>
          ) : (
            options.map((code) => (
              <Checkbox
                key={code}
                checked={selected.includes(code)}
                onChange={(event) =>
                  setChosen((current) =>
                    event.target.checked ? [...current, code] : current.filter((c) => c !== code),
                  )
                }
              >
                {GRANTABLE[code]}
              </Checkbox>
            ))
          )}
          {errors.actions && <p className="text-xs font-medium text-danger-text">{errors.actions}</p>}
        </FieldGroup>
        <Notice tone="warning">
          Support will be able to {selected.length ? "do the things ticked above" : "act"} in your
          records until the time you chose. It can never change who has access to the system.
        </Notice>
        <ActionError failure={failure} forbidden="You do not have permission to give support access." />
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? "Authorizing…" : "Authorize support access"}
        </Button>
      </form>
    </Section>
  );
}
