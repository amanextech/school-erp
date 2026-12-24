"use client";

import { useState, type FormEvent } from "react";

import { ConfirmDialog, useAction } from "@/components/api-states";
import {
  AUDIT_CATEGORIES,
  PAGE_SIZE,
  auditCategoryLabel,
  createEmergencySuspension,
  createRecoveryCase,
  decideRecoveryCase,
  executeRecoveryCase,
  getAuditEvent,
  getAuditSummary,
  getEmergencySuspension,
  listAuditEvents,
  listEmergencySuspensions,
  listOverdueEmergencySuspensions,
  listPlatformApprovals,
  listPlatformSecurityEvents,
  listPlatformSupportGrants,
  listRecoveryCases,
  personName,
  reviewEmergencySuspension,
  type AuditActor,
  type EmergencySuspension,
  type PlatformSupportGrant,
} from "@/lib/api/platform";
import { useCapabilities } from "@/lib/capabilities";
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
import { AssistedCasesPanel, MaintenancePanel, SecurityAlertsPanel } from "./auth-security";

const when = formatDateTime;

const GRANT_STATE: Record<string, { label: string; tone: "green" | "orange" | "grey" | "blue" }> = {
  ACTIVE: { label: "Active", tone: "green" },
  SCHEDULED: { label: "Scheduled", tone: "blue" },
  EXPIRED: { label: "Expired", tone: "grey" },
  REVOKED: { label: "Revoked", tone: "orange" },
  INEFFECTIVE: { label: "Ineffective", tone: "grey" },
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
  const [activeOffset, setActiveOffset] = useState(0);
  const [historyOffset, setHistoryOffset] = useState(0);
  const activeRes = useResource(
    () => (allowed ? listPlatformSupportGrants({ state: "ACTIVE", limit: PAGE_SIZE, offset: activeOffset }) : notPermitted()),
    `support:ACTIVE:${allowed}:${activeOffset}`,
  );
  const historyRes = useResource(
    () => (allowed ? listPlatformSupportGrants({ state: "HISTORY", limit: PAGE_SIZE, offset: historyOffset }) : notPermitted()),
    `support:HISTORY:${allowed}:${historyOffset}`,
  );
  const countsData = activeRes.resource.state === "ready"
    ? activeRes.resource.data
    : historyRes.resource.state === "ready"
      ? historyRes.resource.data
      : null;

  return (
    <>
      <PageHeading
        title="Support Access"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Explicit, time-limited support grants for institutional assistance."
      />
      <Metrics
        items={[
          { label: "Scheduled Grants", icon: "clock", tone: "orange", value: countsData ? (countsData.counts.SCHEDULED ?? 0) : null },
          { label: "Active Grants", icon: "check", tone: "green", value: countsData ? (countsData.counts.ACTIVE ?? 0) : null },
          { label: "Expired / Revoked / Ineffective", icon: "history", tone: "indigo", value: countsData ? (countsData.counts.EXPIRED ?? 0) + (countsData.counts.REVOKED ?? 0) + (countsData.counts.INEFFECTIVE ?? 0) : null },
        ]}
      />
      {countsData && (
        <p className="pa-muted pa-tiny">
          {countsData.scope === "ALL" ? "Platform Owner oversight: every grant is listed." : "Only grants that name you are listed."}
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
        {(tab) => {
          if (tab === "requests") {
            return (
              <Panel title="Support Access Requests">
                <NotAvailable>
                  The backend has no support-request workflow: an institution authorizes a grant
                  directly, for a named operator, purpose, scope and time limit. Nothing is pending here.
                </NotAvailable>
              </Panel>
            );
          }
          const current = tab === "active" ? activeRes : historyRes;
          const currentOffset = tab === "active" ? activeOffset : historyOffset;
          const setCurrentOffset = tab === "active" ? setActiveOffset : setHistoryOffset;
          const tabData = current.resource.state === "ready" ? current.resource.data : null;
          return (
            <Panel title={tab === "active" ? "Active Support Access" : "Support Access History"}>
              {!allowed && <NotAvailable>Support grants are visible to the Platform Owner, Support and Security roles.</NotAvailable>}
              {allowed && current.resource.state === "loading" && <Loading label="Loading support grants" />}
              {allowed && current.resource.state === "failed" && <FailureCallout failure={current.resource.failure} onRetry={current.retry} />}
              {tabData && (
                <>
                  <GrantTable
                    grants={tabData.items}
                    empty={tab === "active" ? "No active grants." : "No expired, revoked or ineffective grants."}
                  />
                  <Pager
                    total={tabData.total ?? tabData.items.length}
                    offset={currentOffset}
                    pageSize={PAGE_SIZE}
                    onMove={setCurrentOffset}
                  />
                </>
              )}
            </Panel>
          );
        }}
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
  const owner = roles.includes(PLATFORM_OWNER);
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
      <Tabs
        label="Audit and security views"
        tabs={[
          { key: "audit", label: "Audit Events" },
          { key: "security", label: "Security Events" },
        ]}
      >
        {(tab) =>
          tab === "security" ? (
            <SecurityEventsPanel owner={owner} />
          ) : (
            <>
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
          )
        }
      </Tabs>
    </>
  );
}

function SecurityEventsPanel({ owner }: { owner: boolean }) {
  const [filters, setFilters] = useState({ category: "", outcome: "", from: "", to: "", offset: 0 });
  const [draft, setDraft] = useState(filters);
  const key = JSON.stringify(filters);
  const res = useResource(
    () =>
      owner
        ? listPlatformSecurityEvents({
            category: filters.category || undefined,
            outcome: filters.outcome || undefined,
            from: filters.from || undefined,
            to: filters.to || undefined,
            offset: filters.offset,
          })
        : notPermitted(),
    `sec-feed:${owner}:${key}`,
  );
  const data = res.resource.state === "ready" ? res.resource.data : null;

  return (
    <Panel title="Platform Security Events (PLAT-032)" icon="warning" testId="security-events-feed">
      {!owner ? (
        <NotAvailable>The platform security-event feed is visible to the Platform Owner only.</NotAvailable>
      ) : (
        <>
          <form
            className="pa-filters"
            onSubmit={(e) => {
              e.preventDefault();
              setFilters({ ...draft, offset: 0 });
            }}
          >
            <Field label="Category">
              {(props) => (
                <select {...props} value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })}>
                  <option value="">All categories</option>
                  <option value="AUTHENTICATION">Authentication</option>
                  <option value="OPERATORS">Operators</option>
                  <option value="SUPPORT">Support</option>
                  <option value="EMERGENCY">Emergency</option>
                  <option value="ACCOUNT_SAFETY">Account Safety</option>
                  <option value="AUTHORIZATION">Authorization</option>
                </select>
              )}
            </Field>
            <Field label="Outcome">
              {(props) => (
                <select {...props} value={draft.outcome} onChange={(e) => setDraft({ ...draft, outcome: e.target.value })}>
                  <option value="">All outcomes</option>
                  <option value="SUCCESS">Success</option>
                  <option value="DENIED">Denied</option>
                </select>
              )}
            </Field>
            <Field label="From">
              {(props) => <input {...props} type="date" value={draft.from} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />}
            </Field>
            <Field label="To">
              {(props) => <input {...props} type="date" value={draft.to} onChange={(e) => setDraft({ ...draft, to: e.target.value })} />}
            </Field>
            <button type="submit" {...buttonProps("secondary")}>
              Apply
            </button>
          </form>
          {res.resource.state === "loading" && <Loading label="Loading security events" />}
          {res.resource.state === "failed" && <FailureCallout failure={res.resource.failure} onRetry={res.retry} />}
          {data && (
            <>
              <DataTable columns={["When", "Category / Type", "Outcome", "Summary"]} empty="No security events match.">
                {data.items.map((ev) => (
                  <tr key={ev.event_id} data-testid="security-event-row">
                    <td>{when(ev.occurred_at)}</td>
                    <td>
                      <strong>{ev.event_type}</strong>
                      <small>{ev.category}{ev.organization_id ? ` · Org #${ev.organization_id}` : ""}</small>
                    </td>
                    <td>
                      <Badge tone={ev.outcome === "SUCCESS" ? "green" : "red"}>{ev.outcome}</Badge>
                    </td>
                    <td>{ev.summary}</td>
                  </tr>
                ))}
              </DataTable>
              <Pager total={data.total} offset={filters.offset} pageSize={PAGE_SIZE} onMove={(offset) => setFilters({ ...filters, offset })} />
            </>
          )}
        </>
      )}
    </Panel>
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

// --- PLAT-034 & PLAT-030 (Recovery Cases): Emergency Suspension & Review -----------------

export function EmergencyGovernance() {
  const { assisted } = useCapabilities();
  const { status } = useSession();
  const roles = status.state === "ready" ? status.me.platform_roles : [];
  const isSecurity = roles.includes("PLATFORM_SECURITY");
  const canRead = isSecurity || roles.includes(PLATFORM_OWNER);
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [overdueOffset, setOverdueOffset] = useState(0);
  const [rcOffset, setRcOffset] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [notice, setNotice] = useState<string>();
  const [error, setError] = useState<string>();
  const { pending, run } = useAction();

  // Create suspension form (PLATFORM_SECURITY only)
  const [orgId, setOrgId] = useState("");
  const [userId, setUserId] = useState("");
  const [incidentRef, setIncidentRef] = useState("");
  const [reason, setReason] = useState("");
  const [confidential, setConfidential] = useState(false);

  const listRes = useResource(
    () =>
      canRead
        ? listEmergencySuspensions({ status: statusFilter || undefined, offset })
        : notPermitted(),
    `emerg-list:${canRead}:${statusFilter}:${offset}`,
  );
  const overdueRes = useResource(
    () => (canRead ? listOverdueEmergencySuspensions({ limit: PAGE_SIZE, offset: overdueOffset }) : notPermitted()),
    `emerg-overdue:${canRead}:${overdueOffset}`,
  );
  const detailRes = useResource(
    () => (canRead && selectedId !== null ? getEmergencySuspension(selectedId) : notPermitted()),
    `emerg-detail:${canRead}:${selectedId}`,
  );
  const rcRes = useResource(
    () => (canRead ? listRecoveryCases({ offset: rcOffset }) : notPermitted()),
    `recovery-cases:${canRead}:${rcOffset}`,
  );

  const suspPage = listRes.resource.state === "ready" ? listRes.resource.data : null;
  const overduePage = overdueRes.resource.state === "ready" ? overdueRes.resource.data : null;
  const detail = detailRes.resource.state === "ready" ? detailRes.resource.data : null;
  const rcPage = rcRes.resource.state === "ready" ? rcRes.resource.data : null;

  async function onSuspend(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    setNotice(undefined);
    const res = await run(() =>
      createEmergencySuspension({
        organization_id: Number(orgId),
        user_id: Number(userId),
        incident_reference: incidentRef.trim(),
        reason: reason.trim(),
        confidential,
      }),
    );
    if (!res) return;
    if (res.ok) {
      setOrgId("");
      setUserId("");
      setIncidentRef("");
      setReason("");
      setConfidential(false);
      setNotice(`Emergency suspension #${res.data.id} recorded.`);
      listRes.retry();
      overdueRes.retry();
    } else {
      setError(res.message);
    }
  }

  return (
    <>
      <PageHeading
        title="Emergency Suspensions & Recovery"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Security-emergency account suspension, independent 24-hour review, and sole-administrator recovery cases."
      />
      <Metrics
        items={[
          { label: "Total Suspensions", icon: "warning", tone: "orange", value: suspPage?.total ?? null },
          { label: "Overdue Reviews", icon: "clock", tone: "purple", value: overduePage?.total ?? null },
          { label: "Recovery Cases", icon: "support", tone: "teal", value: rcPage?.total ?? null },
        ]}
      />
      {!canRead ? (
        <Panel title="Emergency Governance">
          <NotAvailable>Emergency suspension oversight is visible to Platform Security and Platform Owner only.</NotAvailable>
        </Panel>
      ) : (
        <Tabs
          label="Emergency governance views"
          tabs={[
            { key: "suspensions", label: "Suspensions" },
            { key: "overdue", label: "Overdue Reviews" },
            { key: "recovery", label: "Recovery Cases" },
            { key: "alerts", label: "Alerts" },
            { key: "maintenance", label: "Maintenance" },
            ...(assisted ? [{ key: "assisted", label: "Assisted Recovery" }] : []),
          ]}
        >
          {(tab) =>
            tab === "alerts" ? (
              <SecurityAlertsPanel />
            ) : tab === "maintenance" ? (
              <MaintenancePanel />
            ) : tab === "assisted" ? (
              <AssistedCasesPanel />
            ) : tab === "overdue" ? (
              <Panel title="Overdue Suspension Reviews" icon="clock" testId="overdue-suspensions">
                {overdueRes.resource.state === "loading" && <Loading label="Loading overdue reviews" />}
                {overdueRes.resource.state === "failed" && <FailureCallout failure={overdueRes.resource.failure} onRetry={overdueRes.retry} />}
                {overduePage && (
                  <>
                    <DataTable columns={["Suspension", "Organization", "Incident", "Due At"]} empty="No overdue reviews.">
                      {overduePage.items.map((o) => (
                        <tr key={o.suspension_id}>
                          <td>#{o.suspension_id}</td>
                          <td>Org #{o.organization_id}</td>
                          <td>{o.incident_reference}</td>
                          <td>{when(o.review_due_at)}</td>
                        </tr>
                      ))}
                    </DataTable>
                    <Pager total={overduePage.total} offset={overdueOffset} pageSize={PAGE_SIZE} onMove={setOverdueOffset} />
                  </>
                )}
              </Panel>
            ) : tab === "recovery" ? (
              <Panel title="Sole-Administrator Recovery Cases" icon="support" testId="recovery-cases-panel">
                {rcRes.resource.state === "loading" && <Loading label="Loading recovery cases" />}
                {rcRes.resource.state === "failed" && <FailureCallout failure={rcRes.resource.failure} onRetry={rcRes.retry} />}
                {rcPage && (
                  <>
                    <DataTable columns={["Case", "Organization", "Suspension", "Identity", "Status"]} empty="No recovery cases.">
                      {rcPage.items.map((c) => (
                        <tr key={c.id}>
                          <td><strong>{c.case_reference}</strong></td>
                          <td>Org #{c.organization_id}</td>
                          <td>#{c.emergency_suspension_id}</td>
                          <td>{c.identity_status}</td>
                          <td><Badge tone={c.status === "APPROVED" ? "green" : c.status === "REJECTED" ? "grey" : "orange"}>{c.status}</Badge></td>
                        </tr>
                      ))}
                    </DataTable>
                    <Pager total={rcPage.total} offset={rcOffset} pageSize={PAGE_SIZE} onMove={setRcOffset} />
                  </>
                )}
                {isSecurity && (
                  <RecoveryCaseActions
                    onDone={() => {
                      rcRes.retry();
                      listRes.retry();
                    }}
                  />
                )}
              </Panel>
            ) : (
              <>
                {isSecurity && (
                  <Panel title="Record Emergency Suspension" icon="warning" testId="create-emergency-suspension">
                    {notice && <Callout tone="success">{notice}</Callout>}
                    {error && <Callout tone="error">{error}</Callout>}
                    <Callout tone="warning">
                      Suspending blocks the account at once and permanently ends its sessions.
                      Releasing it later does not restore them; the person must sign in again.
                    </Callout>
                    <form onSubmit={onSuspend} className="pa-filters">
                      <Field label="Organization ID">
                        {(props) => (
                          <>
                            <input
                              {...props}
                              type="number"
                              min={1}
                              list="emerg-org-options"
                              required
                              value={orgId}
                              onChange={(e) => setOrgId(e.target.value)}
                            />
                            <datalist id="emerg-org-options">
                              {Array.from(
                                new Set([
                                  ...(suspPage?.items.map((s) => s.organization_id) ?? []),
                                  ...(overduePage?.items.map((o) => o.organization_id) ?? []),
                                  ...(rcPage?.items.map((c) => c.organization_id) ?? []),
                                ]),
                              ).map((id) => (
                                <option key={id} value={String(id)}>{`Org #${id}`}</option>
                              ))}
                            </datalist>
                          </>
                        )}
                      </Field>
                      <Field label="User ID">
                        {(props) => <input {...props} type="number" min={1} required value={userId} onChange={(e) => setUserId(e.target.value)} />}
                      </Field>
                      <Field label="Incident reference">
                        {(props) => <input {...props} type="text" maxLength={80} required value={incidentRef} onChange={(e) => setIncidentRef(e.target.value)} />}
                      </Field>
                      <Field label="Reason">
                        {(props) => <input {...props} type="text" maxLength={500} required value={reason} onChange={(e) => setReason(e.target.value)} />}
                      </Field>
                      <label style={{ display: "inline-flex", gap: "0.35rem", alignItems: "center" }}>
                        <input type="checkbox" checked={confidential} onChange={(e) => setConfidential(e.target.checked)} />
                        <span>Confidential</span>
                      </label>
                      <button type="submit" disabled={pending} {...buttonProps("danger")}>
                        {pending ? "Suspending..." : "Suspend Account"}
                      </button>
                    </form>
                  </Panel>
                )}
                <Panel title="Emergency Suspensions" icon="warning" testId="emergency-suspensions-list">
                  <div className="pa-toolbar" style={{ marginBottom: "0.75rem" }}>
                    <select
                      aria-label="Filter suspension status"
                      value={statusFilter}
                      onChange={(e) => {
                        setStatusFilter(e.target.value);
                        setOffset(0);
                      }}
                    >
                      <option value="">All statuses</option>
                      <option value="ACTIVE">Active</option>
                      <option value="RELEASED">Released</option>
                    </select>
                  </div>
                  {suspPage && (
                    <>
                      <DataTable columns={["ID", "Organization / User", "Incident", "Review State", "Status", "Detail"]} empty="No emergency suspensions.">
                        {suspPage.items.map((s: EmergencySuspension) => (
                          <tr key={s.id} data-testid="emergency-suspension-row">
                            <td>#{s.id}</td>
                            <td>Org #{s.organization_id} · User #{s.user_id}</td>
                            <td>{s.incident_reference}</td>
                            <td>{s.review_state}</td>
                            <td><Badge tone={s.status === "RELEASED" ? "green" : "orange"}>{s.status}</Badge></td>
                            <td>
                              <button type="button" {...buttonProps("link")} onClick={() => setSelectedId(s.id)}>
                                Inspect
                              </button>
                            </td>
                          </tr>
                        ))}
                      </DataTable>
                      <Pager total={suspPage.total} offset={offset} pageSize={PAGE_SIZE} onMove={setOffset} />
                    </>
                  )}
                </Panel>
                {detail && (
                  <Panel title={`Suspension #${detail.id} (${detail.incident_reference})`} icon="audit" testId="emergency-suspension-detail">
                    <p><strong>Reason:</strong> {detail.reason}</p>
                    <p><strong>Status:</strong> {detail.status} · <strong>Review State:</strong> {detail.review_state}</p>
                    <DataTable columns={["Review #", "Reviewer", "Outcome", "Reason", "Reviewed At"]} empty="No reviews recorded yet.">
                      {detail.reviews.map((r) => (
                        <tr key={r.id}>
                          <td>#{r.id}</td>
                          <td>Op #{r.reviewer_operator_id}</td>
                          <td><Badge tone={r.outcome === "RELEASE" ? "green" : "blue"}>{r.outcome}</Badge></td>
                          <td>{r.reason}</td>
                          <td>{when(r.reviewed_at)}</td>
                        </tr>
                      ))}
                    </DataTable>
                    {isSecurity && detail.status === "ACTIVE" && (
                      <ReviewForm
                        suspensionId={detail.id}
                        onReviewed={() => {
                          detailRes.retry();
                          listRes.retry();
                          overdueRes.retry();
                        }}
                      />
                    )}
                  </Panel>
                )}
              </>
            )
          }
        </Tabs>
      )}
    </>
  );
}

function ReviewForm({ suspensionId, onReviewed }: { suspensionId: number; onReviewed: () => void }) {
  const [outcome, setOutcome] = useState<"CONTINUE" | "RELEASE">("CONTINUE");
  const [reason, setReason] = useState("");
  const [confirming, setConfirming] = useState(false);

  return (
    <div style={{ marginTop: "1rem" }}>
      <div className="pa-filters">
        <Field label="Review outcome">
          {(props) => (
            <select {...props} value={outcome} onChange={(e) => setOutcome(e.target.value as "CONTINUE" | "RELEASE")}>
              <option value="CONTINUE">CONTINUE</option>
              <option value="RELEASE">RELEASE</option>
            </select>
          )}
        </Field>
        <Field label="Review reason">
          {(props) => <input {...props} type="text" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Independent review justification" />}
        </Field>
        <button type="button" disabled={!reason.trim()} onClick={() => setConfirming(true)} {...buttonProps("primary")}>
          Record Review
        </button>
      </div>
      {confirming && (
        <ConfirmDialog
          title={`Record ${outcome} review for suspension #${suspensionId}?`}
          confirmLabel="Confirm Review"
          danger={outcome === "RELEASE"}
          forbidden="Independent Platform Security operator required (separation of duties)."
          action={() => reviewEmergencySuspension(suspensionId, { outcome, reason: reason.trim() })}
          onDone={() => {
            setConfirming(false);
            setReason("");
            onReviewed();
          }}
          onClose={() => setConfirming(false)}
        >
          <p>
            {outcome === "RELEASE"
              ? "Releasing lets the person sign in again. Sessions ended by the suspension are not restored."
              : "The account stays suspended and its sessions stay ended."}
          </p>
          <p>Reason: {reason.trim()}</p>
        </ConfirmDialog>
      )}
    </div>
  );
}

function RecoveryCaseActions({ onDone }: { onDone: () => void }) {
  const [orgId, setOrgId] = useState("");
  const [suspId, setSuspId] = useState("");
  const [caseRef, setCaseRef] = useState("");
  const [just, setJust] = useState("");
  const [outcome, setOutcome] = useState<"RESTORE_ADMINISTRATOR" | "REPLACE_ADMINISTRATOR">("RESTORE_ADMINISTRATOR");
  const [caseId, setCaseId] = useState("");
  const [decision, setDecision] = useState<"APPROVED" | "REJECTED">("APPROVED");
  const [decReason, setDecReason] = useState("");
  const [execCaseId, setExecCaseId] = useState("");
  const [evidenceRef, setEvidenceRef] = useState("");
  const [replacementEmail, setReplacementEmail] = useState("");
  const [execReason, setExecReason] = useState("");
  const [msg, setMsg] = useState<string>();
  const [err, setErr] = useState<string>();
  const { pending, run } = useAction();

  return (
    <div style={{ marginTop: "1.25rem" }}>
      {msg && <Callout tone="success">{msg}</Callout>}
      {err && <Callout tone="error">{err}</Callout>}
      <form
        className="pa-filters"
        onSubmit={async (e) => {
          e.preventDefault();
          setErr(undefined);
          setMsg(undefined);
          const r = await run(() =>
            createRecoveryCase({
              organization_id: Number(orgId),
              suspension_id: Number(suspId),
              case_reference: caseRef.trim(),
              justification: just.trim(),
              outcome,
            }),
          );
          if (!r) return;
          if (r.ok) {
            setMsg(`Recovery case #${r.data.id} opened (${r.data.outcome}).`);
            onDone();
          } else {
            setErr(r.message);
          }
        }}
      >
        <Field label="Org ID">{(p) => <input {...p} type="number" min={1} required value={orgId} onChange={(e) => setOrgId(e.target.value)} />}</Field>
        <Field label="Suspension ID">{(p) => <input {...p} type="number" min={1} required value={suspId} onChange={(e) => setSuspId(e.target.value)} />}</Field>
        <Field label="Outcome">
          {(p) => (
            <select {...p} value={outcome} onChange={(e) => setOutcome(e.target.value as "RESTORE_ADMINISTRATOR" | "REPLACE_ADMINISTRATOR")}>
              <option value="RESTORE_ADMINISTRATOR">Restore Administrator</option>
              <option value="REPLACE_ADMINISTRATOR">Replace Administrator</option>
            </select>
          )}
        </Field>
        <Field label="Case Ref">{(p) => <input {...p} type="text" required value={caseRef} onChange={(e) => setCaseRef(e.target.value)} />}</Field>
        <Field label="Justification">{(p) => <input {...p} type="text" required value={just} onChange={(e) => setJust(e.target.value)} />}</Field>
        <button type="submit" disabled={pending} {...buttonProps("secondary")}>Open Case</button>
      </form>
      <form
        className="pa-filters"
        style={{ marginTop: "0.75rem" }}
        onSubmit={async (e) => {
          e.preventDefault();
          setErr(undefined);
          setMsg(undefined);
          const r = await run(() =>
            decideRecoveryCase(Number(caseId), { decision, reason: decReason.trim() }),
          );
          if (!r) return;
          if (r.ok) {
            setMsg(`Recovery case #${r.data.id} marked ${r.data.status}.`);
            onDone();
          } else {
            setErr(r.message);
          }
        }}
      >
        <Field label="Case ID">{(p) => <input {...p} type="number" min={1} required value={caseId} onChange={(e) => setCaseId(e.target.value)} />}</Field>
        <Field label="Decision">
          {(p) => (
            <select {...p} value={decision} onChange={(e) => setDecision(e.target.value as "APPROVED" | "REJECTED")}>
              <option value="APPROVED">APPROVED</option>
              <option value="REJECTED">REJECTED</option>
            </select>
          )}
        </Field>
        <Field label="Reason">{(p) => <input {...p} type="text" required value={decReason} onChange={(e) => setDecReason(e.target.value)} />}</Field>
        <button type="submit" disabled={pending} {...buttonProps("primary")}>Decide Case</button>
      </form>
      <form
        className="pa-filters"
        style={{ marginTop: "0.75rem" }}
        onSubmit={async (e) => {
          e.preventDefault();
          setErr(undefined);
          setMsg(undefined);
          const r = await run(() =>
            executeRecoveryCase(Number(execCaseId), {
              identity_evidence_reference: evidenceRef.trim(),
              reason: execReason.trim(),
              replacement_email: replacementEmail.trim() || undefined,
            }),
          );
          if (!r) return;
          if (r.ok) {
            setMsg(`Recovery case #${r.data.id} executed (${r.data.outcome}).`);
            setExecCaseId("");
            setEvidenceRef("");
            setReplacementEmail("");
            setExecReason("");
            onDone();
          } else {
            setErr(r.message);
          }
        }}
      >
        <Field label="Approved Case ID">{(p) => <input {...p} type="number" min={1} required value={execCaseId} onChange={(e) => setExecCaseId(e.target.value)} />}</Field>
        <Field label="Identity Evidence Ref">{(p) => <input {...p} type="text" required maxLength={120} value={evidenceRef} onChange={(e) => setEvidenceRef(e.target.value)} />}</Field>
        <Field label="Replacement Email (if replacing)">{(p) => <input {...p} type="email" maxLength={254} value={replacementEmail} onChange={(e) => setReplacementEmail(e.target.value)} />}</Field>
        <Field label="Execution Reason">{(p) => <input {...p} type="text" required maxLength={500} value={execReason} onChange={(e) => setExecReason(e.target.value)} />}</Field>
        <button type="submit" disabled={pending} {...buttonProps("danger")}>Execute Recovery</button>
      </form>
    </div>
  );
}

// --- PLAT-035: Platform Requests & Approvals Overview (read-only) -----------------------

export function ApprovalsOverview() {
  const { status } = useSession();
  const owner = status.state === "ready" && status.me.platform_roles.includes(PLATFORM_OWNER);
  const [filters, setFilters] = useState({ status: "", category: "", from: "", to: "", offset: 0 });
  const [draft, setDraft] = useState(filters);
  const key = JSON.stringify(filters);
  const res = useResource(
    () =>
      owner
        ? listPlatformApprovals({
            status: filters.status || undefined,
            category: filters.category || undefined,
            from: filters.from || undefined,
            to: filters.to || undefined,
            offset: filters.offset,
          })
        : notPermitted(),
    `approvals:${owner}:${key}`,
  );
  const data = res.resource.state === "ready" ? res.resource.data : null;

  return (
    <>
      <PageHeading
        title="Requests & Approvals Overview"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Read-only cross-institution governance oversight. Institutional decisions remain with authorized Trust and School administrators."
      />
      <Metrics
        items={[
          { label: "Pending", icon: "clock", tone: "orange", value: data ? (data.status_counts.PENDING ?? 0) : null },
          { label: "Approved", icon: "check", tone: "green", value: data ? (data.status_counts.APPROVED ?? 0) : null },
          { label: "Rejected / Expired", icon: "history", tone: "indigo", value: data ? (data.status_counts.REJECTED ?? 0) + (data.status_counts.EXPIRED ?? 0) : null },
        ]}
      />
      <Panel title="Institutional Approvals (Read-Only)" icon="checklist" testId="approvals-overview">
        {!owner ? (
          <NotAvailable>Approvals oversight is visible to the Platform Owner only.</NotAvailable>
        ) : (
          <>
            <form
              className="pa-filters"
              onSubmit={(e) => {
                e.preventDefault();
                setFilters({ ...draft, category: draft.category.trim(), offset: 0 });
              }}
            >
              <Field label="Category">
                {(props) => <input {...props} type="text" value={draft.category} placeholder="e.g. FEE_CONCESSION" onChange={(e) => setDraft({ ...draft, category: e.target.value })} />}
              </Field>
              <Field label="Status">
                {(props) => (
                  <select {...props} value={draft.status} onChange={(e) => setDraft({ ...draft, status: e.target.value })}>
                    <option value="">All statuses</option>
                    <option value="PENDING">Pending</option>
                    <option value="APPROVED">Approved</option>
                    <option value="REJECTED">Rejected</option>
                    <option value="CANCELLED">Cancelled</option>
                    <option value="EXPIRED">Expired</option>
                  </select>
                )}
              </Field>
              <Field label="From">{(p) => <input {...p} type="date" value={draft.from} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />}</Field>
              <Field label="To">{(p) => <input {...p} type="date" value={draft.to} onChange={(e) => setDraft({ ...draft, to: e.target.value })} />}</Field>
              <button type="submit" {...buttonProps("secondary")}>Apply</button>
            </form>
            {res.resource.state === "loading" && <Loading label="Loading approvals overview" />}
            {res.resource.state === "failed" && <FailureCallout failure={res.resource.failure} onRetry={res.retry} />}
            {data && (
              <>
                <DataTable columns={["Institution", "Category / Action", "Submitted", "Pending", "Status"]} empty="No institutional approval requests.">
                  {data.items.map((item) => (
                    <tr key={item.id} data-testid="approval-overview-row">
                      <td><strong>{item.organization_name}</strong><small>{item.scope_type}</small></td>
                      <td><strong>{item.category}</strong><small>{item.requested_action}</small></td>
                      <td>{when(item.submitted_at)}</td>
                      <td>{item.pending_seconds !== null ? `${Math.round(item.pending_seconds / 60)} min` : "—"}</td>
                      <td><Badge tone={item.status === "APPROVED" ? "green" : item.status === "PENDING" ? "orange" : "grey"}>{item.status}</Badge></td>
                    </tr>
                  ))}
                </DataTable>
                <Pager total={data.total} offset={filters.offset} pageSize={PAGE_SIZE} onMove={(offset) => setFilters({ ...filters, offset })} />
              </>
            )}
          </>
        )}
      </Panel>
    </>
  );
}
