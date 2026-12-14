"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import { ConfirmDialog } from "@/components/api-states";
import { FirstAdminForm } from "@/components/trusts/common";
import type { ApiResult } from "@/lib/api/client";
import { setOrganizationActive } from "@/lib/api/organizations";
import {
  PAGE_SIZE,
  getRegistryOrganization,
  getRegistrySchool,
  listOrganizationAdminInvitations,
  listRegistryOrganizations,
  listRegistrySchools,
  personName,
  type RegistryOrganizationDetail,
} from "@/lib/api/platform";
import { formatDate } from "@/lib/format";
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
} from "../ui";

/**
 * Pages 2, 3, 5 and 6 — the Organization and School registry screens
 * (GROUP-C-PLATFORM-OPERATIONS-001).
 *
 * They read platform registry metadata from GET /platform/organizations and /platform/schools:
 * names, type, lifecycle and onboarding state, the parent relationship and the record version a
 * lifecycle change needs. No student, guardian, staff, attendance, academic or fee record is
 * read; institutional data stays behind the institution's own authorization.
 */

const positiveId = (value: string | string[] | undefined) => {
  const text = Array.isArray(value) ? value[0] : value;
  return text && /^[1-9]\d{0,17}$/.test(text) ? Number(text) : null;
};

function useIsOwner() {
  const { status } = useSession();
  return status.state === "ready" && status.me.platform_roles.includes(PLATFORM_OWNER);
}

const STATUS_LABEL: Record<string, string> = { ACTIVE: "Active", INACTIVE: "Inactive" };
const TYPE_LABEL: Record<string, string> = { TRUST: "Trust", STANDALONE_SCHOOL: "Standalone school" };
const ADMIN_LABEL: Record<string, string> = {
  APPOINTED: "Appointed",
  INVITED: "Invitation pending",
  NONE: "Not appointed",
};

const statusTone = (status: string) => (status === "ACTIVE" ? "green" : "orange");

function StatusBadge({ status }: { status: string }) {
  return <Badge tone={statusTone(status)}>{STATUS_LABEL[status] ?? status}</Badge>;
}

function DirectoryFilters({
  placeholder,
  search,
  status,
  onApply,
}: {
  placeholder: string;
  search: string;
  status: string;
  onApply: (search: string, status: string) => void;
}) {
  const [text, setText] = useState(search);
  function submit(event: FormEvent) {
    event.preventDefault();
    onApply(text.trim(), status);
  }
  return (
    <form className="pa-filters" onSubmit={submit} role="search">
      <Field label="Search">
        {(props) => (
          <input {...props} type="search" placeholder={placeholder} value={text} maxLength={100} onChange={(e) => setText(e.target.value)} />
        )}
      </Field>
      <Field label="Status">
        {(props) => (
          <select {...props} value={status} onChange={(e) => onApply(text.trim(), e.target.value)}>
            <option value="">All statuses</option>
            <option value="ACTIVE">Active</option>
            <option value="INACTIVE">Inactive</option>
          </select>
        )}
      </Field>
      <button type="submit" {...buttonProps("secondary")}>
        <Icon name="search" size={16} />
        Search
      </button>
      <button
        type="button"
        {...buttonProps("link")}
        onClick={() => {
          setText("");
          onApply("", "");
        }}
      >
        Reset
      </button>
    </form>
  );
}

/** A secondary utility: open an organization by the number registration reported. */
function OpenById() {
  const router = useRouter();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string>();

  function open(event: FormEvent) {
    event.preventDefault();
    const id = positiveId(value.trim());
    if (!id) {
      setError("Enter the organization number as a whole number, for example 12.");
      return;
    }
    setError(undefined);
    router.push(`/platform/organizations/${id}`);
  }

  return (
    <form className="pa-open-by-id" onSubmit={open} noValidate>
      <Field label="Organization number" error={error} hint="Shown when a Trust is registered or a school is onboarded.">
        {(props) => <input {...props} inputMode="numeric" value={value} onChange={(e) => setValue(e.target.value)} />}
      </Field>
      <button type="submit" {...buttonProps("secondary")}>
        <Icon name="arrow" size={16} />
        Open
      </button>
    </form>
  );
}

/** Page 2 — Organizations & Trusts (/platform/organizations). */
export function OrganizationsDirectory() {
  const owner = useIsOwner();
  const [filters, setFilters] = useState({ search: "", status: "", offset: 0 });
  const key = JSON.stringify(filters);
  const { resource, retry } = useResource(() => listRegistryOrganizations(filters), `orgs:${key}`);
  const page = resource.state === "ready" ? resource.data : null;
  const counts = page?.status_counts;

  return (
    <>
      <PageHeading
        title="Organizations & Trusts"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Find, review and administer registered educational organizations."
        action={
          owner ? (
            <Link href="/platform/organizations/new" {...buttonProps("primary")}>
              <Icon name="plus" size={16} />
              Register Trust
            </Link>
          ) : undefined
        }
      />
      <Metrics
        items={[
          { label: "Total Organizations", icon: "organizations", tone: "purple", value: counts ? (counts.ACTIVE ?? 0) + (counts.INACTIVE ?? 0) : null },
          { label: "Active", icon: "check", tone: "green", value: counts ? (counts.ACTIVE ?? 0) : null },
          { label: "Onboarding Pending", icon: "clock", tone: "orange", value: page ? page.onboarding_pending : null },
        ]}
      />
      <Panel title="Organization Directory" icon="filter" testId="organization-directory">
        <DirectoryFilters
          placeholder="Name or organization number"
          search={filters.search}
          status={filters.status}
          onApply={(search, status) => setFilters({ search, status, offset: 0 })}
        />
        {resource.state === "loading" && <Loading label="Loading organizations" />}
        {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
        {page && (
          <>
            <DataTable columns={["Organization", "Status", "Schools", "Action"]} empty={filters.search || filters.status ? "No organizations match these filters." : "No organizations are registered yet."}>
              {page.items.map((org) => (
                <tr key={org.id} data-testid="organization-row">
                  <td>
                    <strong>{org.display_name}</strong>
                    <small>
                      {TYPE_LABEL[org.organization_type] ?? org.organization_type} · #{org.id} · Registered {formatDate(org.created_at)}
                    </small>
                  </td>
                  <td>
                    <StatusBadge status={org.status} />{" "}
                    {org.onboarding_status === "PENDING" && <Badge tone="orange">Onboarding pending</Badge>}
                  </td>
                  <td>{org.school_count}</td>
                  <td>
                    <Link href={`/platform/organizations/${org.id}`} {...buttonProps("link")}>
                      View Details
                    </Link>
                  </td>
                </tr>
              ))}
            </DataTable>
            <Pager total={page.total} offset={filters.offset} pageSize={PAGE_SIZE} onMove={(offset) => setFilters({ ...filters, offset })} />
          </>
        )}
      </Panel>
      <Panel title="Open by Number" icon="search">
        <p className="pa-muted">A secondary shortcut when you already know an organization&rsquo;s number.</p>
        <OpenById />
      </Panel>
    </>
  );
}

function DataGrid({ rows }: { rows: [label: string, value: ReactNode][] }) {
  return (
    <dl className="pa-data-grid">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value ?? <span className="pa-muted">Not recorded</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Page 3 — Organization Details (/platform/organizations/[organizationId]). */
export function OrganizationDetails() {
  const params = useParams<{ organizationId: string }>();
  const id = positiveId(params.organizationId);
  const owner = useIsOwner();
  const { resource, reload, retry } = useResource(
    () => (id ? getRegistryOrganization(id) : Promise.resolve({ ok: false, kind: "not_found", message: "" } as const)),
    `org:${id}`,
  );

  const crumbs = [{ href: "/platform/organizations", label: "Organizations & Trusts" }, { label: "Organization Details" }];
  const back = { href: "/platform/organizations", label: "Back to Organizations" };
  if (!id) {
    return (
      <>
        <PageHeading title="Organization Details" crumbs={crumbs} back={back} />
        <NotAvailable testId="invalid-organization">That is not a valid organization number.</NotAvailable>
      </>
    );
  }
  if (resource.state !== "ready") {
    return (
      <>
        <PageHeading title="Organization Details" crumbs={crumbs} back={back} />
        {resource.state === "loading" ? (
          <Loading label="Loading organization" />
        ) : resource.failure.kind === "not_found" ? (
          <Callout tone="warning">No organization has number {id}.</Callout>
        ) : (
          <FailureCallout failure={resource.failure} onRetry={retry} />
        )}
      </>
    );
  }
  const org = resource.data;

  return (
    <>
      <PageHeading
        title="Organization Details"
        back={back}
        description={`Organization #${org.id} · Platform registration record.`}
        crumbs={crumbs}
      />
      <div className="pa-entity">
        <div className="pa-large-icon pa-bg-purple">
          <Icon name="organizations" tone="purple" size={28} />
        </div>
        <div>
          <h2>{org.display_name}</h2>
          <StatusBadge status={org.status} />{" "}
          {org.onboarding_status === "PENDING" && <Badge tone="orange">Onboarding pending</Badge>}
        </div>
      </div>
      <Tabs
        label="Organization sections"
        tabs={[
          { key: "overview", label: "Overview" },
          { key: "schools", label: `Schools (${org.school_count})` },
          { key: "admins", label: "Administrators" },
          { key: "lifecycle", label: "Lifecycle" },
        ]}
      >
        {(tab) =>
          tab === "overview" ? (
            <Panel title="Organization Information" icon="organizations">
              <DataGrid
                rows={[
                  ["Organization ID", org.id],
                  ["Registered name", org.legal_name],
                  ["Display name", org.display_name],
                  ["Type", TYPE_LABEL[org.organization_type] ?? org.organization_type],
                  ["Status", STATUS_LABEL[org.status] ?? org.status],
                  ["Onboarding", org.onboarding_status === "PENDING" ? "Pending" : "Complete"],
                  ["Registered on", formatDate(org.created_at)],
                  ["Time zone", org.timezone],
                  ["Address", org.contact_address],
                  ["Contact email", org.contact_email],
                  ["Contact phone", org.contact_phone],
                ]}
              />
              <p className="pa-muted pa-tiny">
                Registration number, state and city are not yet collected by the platform registry.
              </p>
            </Panel>
          ) : tab === "schools" ? (
            <Panel title="Associated Schools" icon="schools">
              <DataTable columns={["School", "Code", "Status", "Action"]} empty="No schools are registered under this organization.">
                {org.schools.map((school) => (
                  <tr key={school.id}>
                    <td>
                      <strong>{school.display_name}</strong>
                    </td>
                    <td>{school.school_code}</td>
                    <td>
                      <StatusBadge status={school.status} />
                    </td>
                    <td>
                      <Link href={`/platform/schools/${school.id}`} {...buttonProps("link")}>
                        View Details
                      </Link>
                    </td>
                  </tr>
                ))}
              </DataTable>
              <p className="pa-muted pa-tiny">Registration metadata only; school records stay with the institution.</p>
            </Panel>
          ) : tab === "admins" ? (
            <Panel title="First Super Administrator" icon="operators">
              <div className="pa-info-strip">
                <strong>Current state</strong>
                <Badge tone={org.administrator_state === "APPOINTED" ? "green" : org.administrator_state === "INVITED" ? "orange" : "grey"}>
                  {ADMIN_LABEL[org.administrator_state] ?? org.administrator_state}
                </Badge>
              </div>
              {org.administrator_state === "APPOINTED" ? (
                <p className="pa-muted">
                  This organization has its administrator. Later administrator changes follow the
                  institution&rsquo;s own authorized workflows, not platform-side access.
                </p>
              ) : owner && org.status === "ACTIVE" ? (
                <div className="pa-embedded">
                  <p className="pa-muted">
                    Invitation-based: the administrator verifies their identity and chooses their own
                    credentials. No password is created here.
                    {org.administrator_state === "INVITED" && " Appointing again replaces the pending invitation."}
                  </p>
                  <FirstAdminForm organizationId={org.id} />
                </div>
              ) : (
                <NotAvailable>
                  {owner
                    ? "Only an active organization can receive a first Super Administrator."
                    : "Only a Platform Owner can appoint a first Super Administrator."}
                </NotAvailable>
              )}
              {owner && <AdminInvitationHistory organizationId={org.id} />}
            </Panel>
          ) : (
            <OrganizationLifecycle org={org} owner={owner} onChanged={reload} />
          )
        }
      </Tabs>
    </>
  );
}

function AdminInvitationHistory({ organizationId }: { organizationId: number }) {
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const { resource, retry } = useResource(
    () =>
      listOrganizationAdminInvitations(organizationId, {
        status: statusFilter || undefined,
        offset,
      }),
    `org-admin-invitations:${organizationId}:${statusFilter}:${offset}`,
  );
  const data = resource.state === "ready" ? resource.data : null;
  const tone = (s: string) =>
    s === "ACCEPTED" ? "green" : s === "PENDING" ? "orange" : "grey";

  return (
    <div style={{ marginTop: "1.25rem" }} data-testid="admin-invitation-history">
      <div className="pa-toolbar" style={{ marginBottom: "0.75rem" }}>
        <strong>First-Administrator Invitation History</strong>
        <label>
          <span className="sr-only">Filter invitation status</span>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            <option value="PENDING">Pending</option>
            <option value="ACCEPTED">Accepted</option>
            <option value="EXPIRED">Expired</option>
            <option value="REVOKED">Revoked</option>
          </select>
        </label>
      </div>
      {resource.state === "loading" && <Loading label="Loading invitation history" />}
      {resource.state === "failed" && (
        <FailureCallout failure={resource.failure} onRetry={retry} />
      )}
      {data && (
        <>
          <DataTable
            columns={["Recipient", "Issued", "Expires", "Issuer", "Status"]}
            empty="No first-administrator invitations recorded."
          >
            {data.items.map((inv) => (
              <tr key={inv.id} data-testid="admin-invitation-row">
                <td>{inv.recipient_masked}</td>
                <td>{formatDate(inv.created_at)}</td>
                <td>{formatDate(inv.expires_at)}</td>
                <td>
                  {personName(inv.issuer_first_name, inv.issuer_last_name) ??
                    inv.issuer_username ??
                    (inv.issuer_user_id ? `User #${inv.issuer_user_id}` : "System")}
                </td>
                <td>
                  <Badge tone={tone(inv.status)}>{inv.status}</Badge>
                </td>
              </tr>
            ))}
          </DataTable>
          <Pager
            total={data.total}
            pageSize={PAGE_SIZE}
            offset={offset}
            onMove={setOffset}
          />
        </>
      )}
    </div>
  );
}

/**
 * Activate / deactivate through the existing audited endpoints. The record version comes from
 * the registry read; a newer change (409) is reported and the record re-read, never overridden.
 */
function OrganizationLifecycle({
  org,
  owner,
  onChanged,
}: {
  org: RegistryOrganizationDetail;
  owner: boolean;
  onChanged: () => void;
}) {
  const activate = org.status !== "ACTIVE";
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState<{ tone: "success" | "warning"; text: string }>();

  function review(event: FormEvent) {
    event.preventDefault();
    if (reason.trim().length < 5) {
      setError("Give the reason for this change (at least 5 characters).");
      return;
    }
    setError(undefined);
    setConfirming(true);
  }

  return (
    <Panel title="Organization Lifecycle" icon="refresh">
      <div className="pa-info-strip">
        <strong>Current status</strong>
        <StatusBadge status={org.status} />
      </div>
      {notice && (
        <Callout tone={notice.tone} role="status">
          {notice.text}
        </Callout>
      )}
      {owner ? (
        <form onSubmit={review} noValidate>
          <Field label="Action">
            {(props) => <input {...props} type="text" readOnly value={activate ? "Activate organization" : "Deactivate organization"} />}
          </Field>
          <Field label="Reason for change" required error={error} hint="Recorded in the platform audit log.">
            {(props) => (
              <textarea {...props} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="Reason required for the audited lifecycle action" />
            )}
          </Field>
          <button type="submit" {...buttonProps(activate ? "primary" : "danger")}>
            <Icon name={activate ? "check" : "warning"} size={16} />
            {activate ? "Activate" : "Deactivate"}
          </button>
        </form>
      ) : (
        <NotAvailable>Only a Platform Owner can change an organization&rsquo;s status.</NotAvailable>
      )}
      <p className="pa-muted pa-tiny">
        Changes are audited and protected against concurrent edits. Version {org.row_version} of this record is shown.
      </p>
      {confirming && (
        <ConfirmDialog
          title={activate ? `Activate ${org.display_name}?` : `Deactivate ${org.display_name}?`}
          confirmLabel={activate ? "Activate" : "Deactivate"}
          danger={!activate}
          forbidden="Changing an organization's status requires the Platform Owner role."
          action={(): Promise<ApiResult<unknown>> =>
            setOrganizationActive(org.id, activate, { expected_row_version: org.row_version, reason: reason.trim() })
          }
          onDone={() => {
            setConfirming(false);
            setReason("");
            setNotice({ tone: "success", text: activate ? "The organization is active." : "The organization is inactive." });
            onChanged();
          }}
          onConflict={() => {
            setConfirming(false);
            setNotice({
              tone: "warning",
              text: "Someone changed this organization after it was loaded. The latest record is shown; review it before trying again.",
            });
            onChanged();
          }}
          onClose={() => setConfirming(false)}
        >
          <p>
            {activate
              ? "The organization becomes active again."
              : "The organization becomes inactive. Its records are kept; nothing is deleted."}{" "}
            Reason: &ldquo;{reason.trim()}&rdquo;
          </p>
        </ConfirmDialog>
      )}
    </Panel>
  );
}

/** Page 5 — Schools (/platform/schools). */
export function SchoolsDirectory() {
  const owner = useIsOwner();
  const [filters, setFilters] = useState({ search: "", status: "", offset: 0 });
  const key = JSON.stringify(filters);
  const { resource, retry } = useResource(() => listRegistrySchools(filters), `schools:${key}`);
  const page = resource.state === "ready" ? resource.data : null;
  const counts = page?.status_counts;

  return (
    <>
      <PageHeading
        title="Schools"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Platform-wide school directory and registration status."
        action={
          owner ? (
            <Link href="/platform/schools/new" {...buttonProps("primary")}>
              <Icon name="plus" size={16} />
              Onboard School
            </Link>
          ) : undefined
        }
      />
      <Metrics
        items={[
          { label: "Registered Schools", icon: "schools", tone: "blue", value: counts ? (counts.ACTIVE ?? 0) + (counts.INACTIVE ?? 0) : null },
          { label: "Active", icon: "check", tone: "green", value: counts ? (counts.ACTIVE ?? 0) : null },
          { label: "Inactive", icon: "clock", tone: "orange", value: counts ? (counts.INACTIVE ?? 0) : null },
        ]}
      />
      <Panel title="School Directory" icon="search" testId="school-directory">
        <DirectoryFilters
          placeholder="School name, code or Trust"
          search={filters.search}
          status={filters.status}
          onApply={(search, status) => setFilters({ search, status, offset: 0 })}
        />
        {resource.state === "loading" && <Loading label="Loading schools" />}
        {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
        {page && (
          <>
            <DataTable columns={["School", "Organization", "Status / Action"]} empty={filters.search || filters.status ? "No schools match these filters." : "No schools are registered yet."}>
              {page.items.map((school) => (
                <tr key={school.id} data-testid="school-row">
                  <td>
                    <strong>{school.display_name}</strong>
                    <small>
                      {school.school_code} · #{school.id}
                    </small>
                  </td>
                  <td>
                    <Link href={`/platform/organizations/${school.organization.id}`} className="pa-text-link">
                      {school.organization.display_name}
                    </Link>
                    <small>{TYPE_LABEL[school.organization.organization_type] ?? school.organization.organization_type}</small>
                  </td>
                  <td>
                    <StatusBadge status={school.status} />{" "}
                    <Link href={`/platform/schools/${school.id}`} {...buttonProps("link")}>
                      View Details
                    </Link>
                  </td>
                </tr>
              ))}
            </DataTable>
            <Pager total={page.total} offset={filters.offset} pageSize={PAGE_SIZE} onMove={(offset) => setFilters({ ...filters, offset })} />
          </>
        )}
        <p className="pa-muted pa-tiny">
          Only platform registration and lifecycle information belongs here, never private
          institutional records.
        </p>
      </Panel>
    </>
  );
}

/** Page 6 — School Details (/platform/schools/[schoolId]). */
export function SchoolDetails() {
  const params = useParams<{ schoolId: string }>();
  const id = positiveId(params.schoolId);
  const { resource, retry } = useResource(
    () => (id ? getRegistrySchool(id) : Promise.resolve({ ok: false, kind: "not_found", message: "" } as const)),
    `school:${id}`,
  );
  const crumbs = [{ href: "/platform/schools", label: "Schools" }, { label: "School Details" }];
  const back = { href: "/platform/schools", label: "Back to Schools" };
  if (!id) {
    return (
      <>
        <PageHeading title="School Details" crumbs={crumbs} back={back} />
        <NotAvailable testId="invalid-school">That is not a valid school number.</NotAvailable>
      </>
    );
  }
  if (resource.state !== "ready") {
    return (
      <>
        <PageHeading title="School Details" crumbs={crumbs} back={back} />
        {resource.state === "loading" ? (
          <Loading label="Loading school" />
        ) : resource.failure.kind === "not_found" ? (
          <Callout tone="warning">No school has number {id}.</Callout>
        ) : (
          <FailureCallout failure={resource.failure} onRetry={retry} />
        )}
      </>
    );
  }
  const school = resource.data;
  const parent = school.organization;

  return (
    <>
      <PageHeading title="School Details" description={`School #${school.id} · ${school.school_code}`} crumbs={crumbs} back={back} />
      <div className="pa-entity">
        <div className="pa-large-icon pa-bg-blue">
          <Icon name="schools" tone="blue" size={28} />
        </div>
        <div>
          <h2>{school.display_name}</h2>
          <StatusBadge status={school.status} />
        </div>
      </div>
      <Tabs
        label="School sections"
        tabs={[
          { key: "overview", label: "Overview" },
          { key: "campus", label: "Campus" },
          { key: "admin", label: "Administrator" },
          { key: "lifecycle", label: "Lifecycle" },
        ]}
      >
        {(tab) =>
          tab === "overview" ? (
            <>
              <Panel title="School Information" icon="schools">
                <DataGrid
                  rows={[
                    ["School ID", school.id],
                    ["School name", school.display_name],
                    ["Registered name", school.legal_name],
                    ["School code", school.school_code],
                    [
                      "Parent organization",
                      <Link key="p" href={`/platform/organizations/${parent.id}`} className="pa-text-link">
                        {parent.display_name}
                      </Link>,
                    ],
                    ["Type", school.organization_type === "STANDALONE_SCHOOL" ? "Standalone school" : "Trust-managed school"],
                    ["Status", STATUS_LABEL[school.status] ?? school.status],
                    ["Registered on", formatDate(school.created_at)],
                    ["Address", school.contact_address],
                    ["Contact email", school.contact_email],
                    ["Contact phone", school.contact_phone],
                  ]}
                />
              </Panel>
              <Panel title="Privacy Boundary" icon="lock">
                <p>
                  Platform Administration manages school registration, institutional relationships
                  and authorized onboarding. Student, guardian, staff, attendance and financial
                  records remain isolated.
                </p>
              </Panel>
            </>
          ) : tab === "campus" ? (
            <Panel title="Campuses" icon="pin">
              <NotAvailable>
                Campuses are managed by the institution. The platform registry does not include
                campus details.
              </NotAvailable>
            </Panel>
          ) : tab === "admin" ? (
            <Panel title="School Administrator" icon="operators">
              <p className="pa-muted">
                School administrators are managed by the institution through its approved
                workflows. The organization&rsquo;s first Super Administrator is appointed from{" "}
                <Link href={`/platform/organizations/${parent.id}`} className="pa-text-link">
                  {parent.display_name}
                </Link>
                .
              </p>
            </Panel>
          ) : (
            <Panel title="School Lifecycle" icon="refresh">
              <div className="pa-info-strip">
                <strong>Current status</strong>
                <StatusBadge status={school.status} />
              </div>
              <NotAvailable testId="lifecycle-unavailable">
                Platform-side school activation and deactivation need a product decision on their
                effects (sign-in, records, billing) before they can be offered. No status change is
                available here.
              </NotAvailable>
            </Panel>
          )
        }
      </Tabs>
    </>
  );
}
