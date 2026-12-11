"use client";

import { useState, type FormEvent } from "react";

import {
  AUDIT_CATEGORIES,
  PAGE_SIZE,
  auditCategoryLabel,
  getAuditEvent,
  getAuditSummary,
  listAuditEvents,
  listPlatformSupportGrants,
  personName,
  type AuditActor,
  type PlatformSupportGrant,
} from "@/lib/api/platform";
import { formatDateTime } from "@/lib/format";
import { PLATFORM_OWNER, useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { Icon } from "../icons";
import {
  Badge,
  Callout,
  DataTable,
  FailureCallout,
  Field,
  Loading,
  Metrics,
  NotAvailable,
  PageHeading,
  Pager,
  Panel,
  Tabs,
  buttonProps,
  notPermitted,
} from "../ui";

const when = formatDateTime;

const GRANT_STATE: Record<string, { label: string; tone: "green" | "orange" | "grey" | "blue" }> = {
  ACTIVE: { label: "Active", tone: "green" },
  SCHEDULED: { label: "Scheduled", tone: "blue" },
  EXPIRED: { label: "Expired", tone: "grey" },
  REVOKED: { label: "Revoked", tone: "orange" },
};

/**
 * Page 10 — Support Access (GROUP-C-PLATFORM-OPERATIONS-001). Grants come from
 * GET /platform/support-grants: the Platform Owner sees every grant for oversight; another
 * operator sees the grants that name them. Grants are given and revoked only by the
 * institution; nothing on this page creates, extends or uses one. There is no support-request
 * workflow in the backend, so "Requests" stays empty and says so.
 */
export function SupportAccess() {
  const { status } = useSession();
  const roles = status.state === "ready" ? status.me.platform_roles : [];
  const allowed = roles.some((r) => r === PLATFORM_OWNER || r === "PLATFORM_SUPPORT" || r === "PLATFORM_SECURITY");
  const { resource, retry } = useResource(() => (allowed ? listPlatformSupportGrants() : notPermitted()), `support:${allowed}`);
  const data = resource.state === "ready" ? resource.data : null;
  const active = data?.items.filter((g) => g.state === "ACTIVE" || g.state === "SCHEDULED") ?? [];
  const history = data?.items.filter((g) => g.state === "EXPIRED" || g.state === "REVOKED") ?? [];

  const state = (
    <>
      {!allowed && <NotAvailable>Support grants are visible to the Platform Owner, Support and Security roles.</NotAvailable>}
      {allowed && resource.state === "loading" && <Loading label="Loading support grants" />}
      {allowed && resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
    </>
  );

  return (
    <>
      <PageHeading
        title="Support Access"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Explicit, time-limited support grants for institutional assistance."
      />
      <Metrics
        items={[
          { label: "Pending Requests", icon: "clock", tone: "orange", value: null, note: "No request workflow exists yet" },
          { label: "Active Grants", icon: "check", tone: "green", value: data ? (data.counts.ACTIVE ?? 0) + (data.counts.SCHEDULED ?? 0) : null },
          { label: "Expired or Revoked", icon: "history", tone: "indigo", value: data ? (data.counts.EXPIRED ?? 0) + (data.counts.REVOKED ?? 0) : null },
        ]}
      />
      {data && (
        <p className="pa-muted pa-tiny">
          {data.scope === "ALL" ? "Platform Owner oversight: every grant is listed." : "Only grants that name you are listed."}
        </p>
      )}
      <Tabs
        label="Support access views"
        tabs={[
          { key: "requests", label: "Requests" },
          { key: "active", label: "Active Access" },
          { key: "history", label: "History" },
        ]}
      >
        {(tab) =>
          tab === "requests" ? (
            <Panel title="Support Access Requests">
              <NotAvailable>
                The backend has no support-request workflow: an institution authorizes a grant
                directly, for a named operator, purpose, scope and time limit. Nothing is pending here.
              </NotAvailable>
            </Panel>
          ) : (
            <Panel title={tab === "active" ? "Active Support Access" : "Support Access History"}>
              {state}
              {data && <GrantTable grants={tab === "active" ? active : history} empty={tab === "active" ? "No active grants." : "No expired or revoked grants."} />}
            </Panel>
          )
        }
      </Tabs>
      <Panel title="Customer Data Protection" icon="lock">
        <p>
          No standing access to private student, guardian, staff or financial records. Every
          support grant is authorized by the institution, names one operator, states a purpose,
          is limited in scope and time, can be revoked by the institution at any time and is
          audited. Nothing on this page grants access.
        </p>
      </Panel>
    </>
  );
}

function GrantTable({ grants, empty }: { grants: PlatformSupportGrant[]; empty: string }) {
  return (
    <DataTable columns={["Institution", "Operator", "Purpose / Scope", "Window", "Status"]} empty={empty}>
      {grants.map((grant) => {
        const state = GRANT_STATE[grant.state] ?? { label: grant.state, tone: "grey" as const };
        return (
          <tr key={grant.id} data-testid="support-grant-row">
            <td>
              <strong>{grant.organization_name}</strong>
              <small>{grant.scope_type === "SCHOOL" ? `School #${grant.school_id}` : "Whole organization"}</small>
            </td>
            <td>{personName(grant.operator_first_name, grant.operator_last_name) ?? grant.operator_username ?? `User #${grant.operator_user_id}`}</td>
            <td>
              {grant.reason}
              <small>{grant.actions.join(", ")}</small>
            </td>
            <td>
              {when(grant.starts_at)}
              <small>until {when(grant.expires_at)}</small>
            </td>
            <td>
              <Badge tone={state.tone}>{state.label}</Badge>
            </td>
          </tr>
        );
      })}
    </DataTable>
  );
}

/**
 * Page 11 — Audit Logs & Security (GROUP-C-PLATFORM-OPERATIONS-001). Platform audit events
 * from GET /platform/audit-events (Platform Owner or Security), read-only, with redacted
 * details. Tenant audit history is not shown here; it stays with the institution.
 */
export function AuditLogs() {
  const { status } = useSession();
  const roles = status.state === "ready" ? status.me.platform_roles : [];
  const allowed = roles.some((r) => r === PLATFORM_OWNER || r === "PLATFORM_SECURITY");
  const [filters, setFilters] = useState({ category: "", search: "", from: "", to: "", offset: 0 });
  const [draft, setDraft] = useState(filters);
  const [opened, setOpened] = useState<number | null>(null);
  const key = JSON.stringify(filters);
  const list = useResource(() => (allowed ? listAuditEvents(filters) : notPermitted()), `audit:${allowed}:${key}`);
  const summary = useResource(() => (allowed ? getAuditSummary() : notPermitted()), `audit-summary:${allowed}`).resource;
  const page = list.resource.state === "ready" ? list.resource.data : null;
  const totals = summary.state === "ready" ? summary.data : null;

  function apply(event: FormEvent) {
    event.preventDefault();
    setFilters({ ...draft, search: draft.search.trim(), offset: 0 });
  }

  return (
    <>
      <PageHeading
        title="Audit Logs & Security"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Read-only records of platform actions and security events."
      />
      <Metrics
        items={[
          { label: "Audit Events", icon: "audit", tone: "indigo", value: totals?.audit_events ?? null },
          { label: "Security Events", icon: "warning", tone: "orange", value: totals?.security_events ?? null },
          { label: "Operator Changes", icon: "operators", tone: "teal", value: totals?.operator_changes ?? null },
        ]}
      />
      <Panel title="Filter Activity" icon="search">
        {!allowed && <NotAvailable>Platform audit events are visible to the Platform Owner and Security roles.</NotAvailable>}
        <form className="pa-filters" onSubmit={apply} role="search">
          <Field label="Search events">
            {(props) => (
              <input {...props} type="search" placeholder="Action, actor username, record or reference" maxLength={100} value={draft.search} disabled={!allowed} onChange={(e) => setDraft({ ...draft, search: e.target.value })} />
            )}
          </Field>
          <Field label="Event type">
            {(props) => (
              <select {...props} value={draft.category} disabled={!allowed} onChange={(e) => setDraft({ ...draft, category: e.target.value })}>
                <option value="">All event types</option>
                {AUDIT_CATEGORIES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="From">
            {(props) => <input {...props} type="date" value={draft.from} disabled={!allowed} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />}
          </Field>
          <Field label="To">
            {(props) => <input {...props} type="date" value={draft.to} disabled={!allowed} onChange={(e) => setDraft({ ...draft, to: e.target.value })} />}
          </Field>
          <button type="submit" {...buttonProps("secondary")} disabled={!allowed}>
            <Icon name="search" size={16} />
            Apply
          </button>
          <button
            type="button"
            {...buttonProps("link")}
            disabled={!allowed}
            onClick={() => {
              const reset = { category: "", search: "", from: "", to: "", offset: 0 };
              setDraft(reset);
              setFilters(reset);
            }}
          >
            <Icon name="refresh" size={16} />
            Reset Filters
          </button>
        </form>
      </Panel>
      <Panel title="Activity Log" icon="audit" testId="audit-log">
        {allowed && list.resource.state === "loading" && <Loading label="Loading audit events" />}
        {allowed && list.resource.state === "failed" && <FailureCallout failure={list.resource.failure} onRetry={list.retry} />}
        {page && (
          <>
            <DataTable columns={["Timestamp", "Actor", "Event / Outcome", "Detail"]} empty="No events match these filters.">
              {page.items.map((event) => (
                <tr key={event.id} data-testid="audit-row">
                  <td>{when(event.occurred_at)}</td>
                  <td>
                    {actorName(event.actor)}
                    <small>{event.actor.type === "SYSTEM" ? "Recorded by the system" : event.actor.type === "PLATFORM_OPERATOR" ? "Platform operator" : event.actor.type}</small>
                  </td>
                  <td>
                    <strong>{event.action_code}</strong>
                    <small>
                      {auditCategoryLabel(event.category)} · {event.subject_kind} #{event.subject_id}
                    </small>{" "}
                    <Badge tone={event.outcome === "SUCCESS" ? "green" : "red"}>{event.outcome === "SUCCESS" ? "Success" : event.outcome}</Badge>
                  </td>
                  <td>
                    <button type="button" {...buttonProps("link")} onClick={() => setOpened(event.id)}>
                      View
                    </button>
                  </td>
                </tr>
              ))}
            </DataTable>
            <Pager total={page.total} offset={filters.offset} pageSize={PAGE_SIZE} summary={`${page.total} event(s).`} onMove={(offset) => setFilters({ ...filters, offset })} />
          </>
        )}
        {opened !== null && <AuditDetail id={opened} onClose={() => setOpened(null)} />}
        <Callout>
          Audit records are read-only in administration. Secrets, tokens and contact values are
          redacted; no one can edit or delete them from this application.
        </Callout>
      </Panel>
    </>
  );
}

function actorName(actor: AuditActor) {
  if (actor.type === "SYSTEM") return "System";
  return personName(actor.first_name, actor.last_name) ?? actor.username ?? (actor.user_id ? `User #${actor.user_id}` : "Unknown");
}

function AuditDetail({ id, onClose }: { id: number; onClose: () => void }) {
  const { resource, retry } = useResource(() => getAuditEvent(id), `audit-event:${id}`);
  return (
    <section className="pa-panel pa-audit-detail" aria-label={`Audit event ${id}`} data-testid="audit-detail">
      <div className="pa-panel-head">
        <h3>Event #{id}</h3>
        <button type="button" {...buttonProps("link")} onClick={onClose}>
          Close
        </button>
      </div>
      {resource.state === "loading" && <Loading label="Loading event" />}
      {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
      {resource.state === "ready" && (
        <dl className="pa-data-grid">
          {(
            [
              ["When", when(resource.data.occurred_at)],
              ["Actor", actorName(resource.data.actor)],
              ["Action", resource.data.action_code],
              ["Outcome", resource.data.outcome],
              ["Record", `${resource.data.subject_kind} #${resource.data.subject_id}`],
              ["Organization", resource.data.organization_id ? `#${resource.data.organization_id}` : "None"],
              ["Reference", resource.data.correlation_id],
            ] as [string, string][]
          ).map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
          <div className="pa-wide">
            <dt>Recorded changes (redacted)</dt>
            <dd>
              <pre className="pa-code">{resource.data.changes ? JSON.stringify(resource.data.changes, null, 2) : "None recorded"}</pre>
            </dd>
          </div>
        </dl>
      )}
    </section>
  );
}

/**
 * Page 12 — Platform Configuration. Describes the approved product configuration only:
 * nothing here is editable, no provider is claimed as configured and no secret is shown.
 */
export function PlatformConfiguration() {
  return (
    <>
      <PageHeading
        title="Platform Configuration"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Product identity, module entitlements, security and provider integrations."
      />
      <Tabs
        label="Configuration sections"
        tabs={[
          { key: "general", label: "General" },
          { key: "modules", label: "Modules" },
          { key: "security", label: "Security" },
          { key: "integrations", label: "Integrations" },
        ]}
      >
        {(tab) =>
          tab === "general" ? (
            <>
              <Panel title="Application Identity" icon="settings">
                {[
                  ["English name", "VEENAKSHARA"],
                  ["Hindi name", "वीणाक्षर"],
                  ["Company", "AMANEX Tech Services LLP"],
                  ["Brand palette", "Navy / Purple / Gold / Orange"],
                ].map(([label, value]) => (
                  <Field key={label} label={label}>
                    {(props) => <input {...props} type="text" value={value} readOnly />}
                  </Field>
                ))}
              </Panel>
              <Panel title="Configuration Governance" icon="checklist">
                <p>
                  Brand identity is read-only. Changes require approved configuration workflows;
                  controls that do not exist yet are marked as planned rather than shown as
                  working.
                </p>
              </Panel>
            </>
          ) : tab === "modules" ? (
            <Panel title="Modules & Bundles" icon="overview">
              <div className="pa-info-strip">
                <strong>Student Management + Student Fees</strong>
                <span className="pa-badge" data-tone="orange">
                  Bundled
                </span>
              </div>
              <p className="pa-muted">
                Student Management and Student Fee Management are offered together; they have no
                separate pricing. Pricing and subscription controls are planned and not
                configurable here.
              </p>
            </Panel>
          ) : tab === "security" ? (
            <Panel title="Authentication & Platform Security" icon="lock">
              <ul className="pa-settings-list">
                <SettingRow icon="support" tone="green" title="Authentication and Recovery" detail="Role-based identity controls enforced by the backend" />
                <SettingRow icon="warning" tone="orange" title="Bot protection (Cloudflare Turnstile)" detail="Provider and enforcement are deployment configuration; not editable here" />
                <SettingRow icon="audit" tone="indigo" title="Support Grants & Audit" detail="Scoped, institution-authorized and time-limited access" />
              </ul>
              <p className="pa-muted pa-tiny">
                No security control can be relaxed from this screen.
              </p>
            </Panel>
          ) : (
            <Panel title="Integrations" icon="globe">
              <ul className="pa-settings-list">
                <SettingRow icon="mail" tone="blue" title="Transactional Email" detail="Provider selection pending" pending />
                <SettingRow icon="phone" tone="teal" title="SMS" detail="Provider selection pending" pending />
                <SettingRow icon="globe" tone="green" title="WhatsApp" detail="Future optional channel" pending />
                <SettingRow icon="legal" tone="purple" title="Document Storage" detail="Provider selection pending" pending />
              </ul>
            </Panel>
          )
        }
      </Tabs>
    </>
  );
}

function SettingRow({
  icon,
  tone,
  title,
  detail,
  pending,
}: {
  icon: Parameters<typeof Icon>[0]["name"];
  tone: Parameters<typeof Icon>[0]["tone"];
  title: string;
  detail: string;
  pending?: boolean;
}) {
  return (
    <li>
      <Icon name={icon} tone={tone} />
      <span>
        <strong>{title}</strong>
        <small>{detail}</small>
      </span>
      {pending && (
        <span className="pa-badge" data-tone="grey">
          Not configured
        </span>
      )}
    </li>
  );
}
