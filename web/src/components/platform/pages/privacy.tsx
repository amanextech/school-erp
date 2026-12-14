"use client";

import { useState, type FormEvent } from "react";

import { useAction } from "@/components/api-states";
import {
  PAGE_SIZE,
  getPlatformPrivacyRequest,
  listPlatformPrivacyRequests,
  personName,
  transitionPlatformPrivacyRequest,
} from "@/lib/api/platform";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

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
  buttonProps,
  notPermitted,
} from "../ui";

const PRIVACY_ROLE = "PLATFORM_PRIVACY";

export function PlatformPrivacyRequests() {
  const { status } = useSession();
  const roles = status.state === "ready" ? status.me.platform_roles : [];
  const isPrivacy = roles.includes(PRIVACY_ROLE);
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [toStatus, setToStatus] = useState("IN_REVIEW");
  const [note, setNote] = useState("");
  const [notice, setNotice] = useState<string>();
  const [error, setError] = useState<string>();
  const { pending, run } = useAction();

  const listRes = useResource(
    () =>
      isPrivacy
        ? listPlatformPrivacyRequests({
            status: statusFilter || undefined,
            limit: PAGE_SIZE,
            offset,
          })
        : notPermitted(),
    `platform-privacy:${isPrivacy}:${statusFilter}:${offset}`,
  );
  const detailRes = useResource(
    () => (isPrivacy && selectedId !== null ? getPlatformPrivacyRequest(selectedId) : notPermitted()),
    `platform-privacy-detail:${isPrivacy}:${selectedId}`,
  );

  const page = listRes.resource.state === "ready" ? listRes.resource.data : null;
  const detail = detailRes.resource.state === "ready" ? detailRes.resource.data : null;

  async function onTransition(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    setNotice(undefined);
    setError(undefined);
    const res = await run(() =>
      transitionPlatformPrivacyRequest(detail.id, {
        to_status: toStatus,
        note: note.trim(),
        expected_row_version: detail.row_version,
      }),
    );
    if (!res) return;
    if (res.ok) {
      setNote("");
      setNotice(`Privacy request #${detail.id} updated to ${res.data.status}.`);
      listRes.reload();
      detailRes.reload();
    } else {
      setError(res.message);
    }
  }

  return (
    <>
      <PageHeading
        title="Platform Privacy Requests"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Platform-account data-rights and grievance requests (PLATFORM_PRIVACY role only; institutional requests remain tenant-isolated)."
      />
      <Metrics
        items={[
          { label: "Total Requests", icon: "legal", tone: "indigo", value: page?.total ?? null },
        ]}
      />
      <Panel title="Platform-Account Privacy Queue" icon="legal" testId="platform-privacy-queue">
        {!isPrivacy ? (
          <NotAvailable>
            Platform-account privacy requests are restricted to operators holding the explicit
            PLATFORM_PRIVACY role. Platform Owners and other roles do not have access.
          </NotAvailable>
        ) : (
          <>
            <div className="pa-toolbar" style={{ marginBottom: "0.75rem" }}>
              <select
                aria-label="Filter privacy request status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">All statuses</option>
                <option value="SUBMITTED">Submitted</option>
                <option value="IN_REVIEW">In Review</option>
                <option value="AWAITING_REQUESTER">Awaiting Requester</option>
                <option value="RESOLVED">Resolved</option>
                <option value="REJECTED">Rejected</option>
              </select>
            </div>
            {listRes.resource.state === "loading" && <Loading label="Loading privacy requests" />}
            {listRes.resource.state === "failed" && (
              <FailureCallout failure={listRes.resource.failure} onRetry={listRes.retry} />
            )}
            {page && (
              <>
                <DataTable
                  columns={["ID", "Type", "Status", "Submitted", "Action"]}
                  empty="No platform-account privacy requests."
                >
                  {page.items.map((item) => (
                    <tr key={item.id} data-testid={`platform-privacy-row-${item.id}`}>
                      <td>#{item.id}</td>
                      <td>{item.request_type}</td>
                      <td>
                        <Badge tone={item.status === "RESOLVED" ? "green" : "orange"}>
                          {item.status}
                        </Badge>
                      </td>
                      <td>{formatDateTime(item.created_at) ?? item.created_at}</td>
                      <td>
                        <button
                          type="button"
                          onClick={() => setSelectedId(item.id)}
                          {...buttonProps(selectedId === item.id ? "primary" : "secondary")}
                        >
                          {selectedId === item.id ? "Viewing" : "Inspect"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </DataTable>
                <Pager total={page.total} offset={offset} pageSize={PAGE_SIZE} onMove={setOffset} />
              </>
            )}
          </>
        )}
      </Panel>
      {isPrivacy && detail && (
        <Panel title={`Request #${detail.id}`} icon="legal" testId="platform-privacy-detail">
          {notice && <Callout tone="success">{notice}</Callout>}
          {error && <Callout tone="error">{error}</Callout>}
          <p>
            <strong>Requester:</strong>{" "}
            {personName(detail.requester.first_name, detail.requester.last_name) ??
              detail.requester.username ??
              `User #${detail.requester.user_id}`}
          </p>
          <p>
            <strong>Summary:</strong> {detail.summary}
          </p>
          <form onSubmit={onTransition} className="pa-filters" style={{ marginTop: "0.75rem" }}>
            <Field label="Next status">
              {(props) => (
                <select {...props} value={toStatus} onChange={(e) => setToStatus(e.target.value)}>
                  <option value="IN_REVIEW">In Review</option>
                  <option value="AWAITING_REQUESTER">Awaiting Requester</option>
                  <option value="RESOLVED">Resolved</option>
                  <option value="REJECTED">Rejected</option>
                </select>
              )}
            </Field>
            <Field label="Handler note">
              {(props) => (
                <input
                  {...props}
                  type="text"
                  required
                  maxLength={500}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              )}
            </Field>
            <button type="submit" disabled={pending} {...buttonProps("primary")}>
              {pending ? "Updating…" : "Record Decision"}
            </button>
          </form>
        </Panel>
      )}
    </>
  );
}
