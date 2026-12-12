"use client";

import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  Card,
  DataTable,
  EmptyState,
  FormField,
  Notice,
  Pagination,
  Section,
  Select,
  StatusBadge,
  Textarea,
} from "@/design-system";
import {
  getOrganizationPrivacyRequest,
  listOrganizationPrivacyRequests,
  transitionOrganizationPrivacyRequest,
  type PrivacyRequestHandlerDetail,
  type PrivacyRequestSummary,
} from "@/lib/api/legal";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { RequirePermission } from "./require";
import { useTrust } from "./trust-shell";

const LIMIT = 25;
const OPEN_STATUSES = new Set(["SUBMITTED", "IN_REVIEW", "AWAITING_REQUESTER"]);
type TransitionStatus = "IN_REVIEW" | "AWAITING_REQUESTER" | "RESOLVED" | "REJECTED";

export function OrganizationPrivacyRequests() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<PrivacyRequestHandlerDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [toStatus, setToStatus] = useState<TransitionStatus>("IN_REVIEW");
  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string | undefined>();

  const list = useResource(
    () =>
      listOrganizationPrivacyRequests(trust.id, {
        status: statusFilter || undefined,
        limit: LIMIT,
        offset,
      }),
    `org-privacy-${trust.id}-${statusFilter}-${offset}`,
  );
  const transition = useAction();

  async function openRequest(id: number) {
    setSelectedId(id);
    setDetailError(null);
    const res = await getOrganizationPrivacyRequest(trust.id, id);
    if (res.ok) {
      setDetail(res.data);
    } else {
      setDetail(null);
      setDetailError(res.message);
    }
  }

  async function handleTransition(event: FormEvent) {
    event.preventDefault();
    if (!detail) return;
    if (toStatus !== "IN_REVIEW" && !note.trim()) {
      setNoteError("A note is required when requesting a reply, resolving, or rejecting.");
      return;
    }
    setNoteError(undefined);
    const res = await transition.run(() =>
      transitionOrganizationPrivacyRequest(trust.id, detail.id, {
        to_status: toStatus,
        note: note.trim() || null,
        expected_row_version: detail.row_version,
      }),
    );
    if (res?.ok) {
      setNote("");
      await Promise.all([list.reload(), openRequest(detail.id)]);
    }
  }

  return (
    <RequirePermission codes={["privacy_request.view"]}>
      <div className="space-y-6">
        <Section
          title="Institutional privacy requests"
          description="Data-rights and grievance requests submitted for this institution."
          actions={
            <div className="w-48">
              <Select
                aria-label="Filter by status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">All statuses</option>
                <option value="SUBMITTED">Submitted</option>
                <option value="IN_REVIEW">In review</option>
                <option value="AWAITING_REQUESTER">Awaiting requester</option>
                <option value="RESOLVED">Resolved</option>
                <option value="REJECTED">Rejected</option>
                <option value="WITHDRAWN">Withdrawn</option>
              </Select>
            </div>
          }
        >
          <ResourceView resource={list.resource} onRetry={list.retry} label="Loading privacy requests">
            {(page) =>
              page.items.length === 0 ? (
                <EmptyState title="No institutional privacy requests">
                  Requests submitted for {trust.display_name} appear here for authorized handlers.
                </EmptyState>
              ) : (
                <div className="space-y-3">
                  <DataTable
                    label="Institutional privacy requests"
                    rows={page.items}
                    rowKey={(row: PrivacyRequestSummary) => row.id}
                    columns={[
                      { header: "Reference", cell: (row) => row.reference },
                      { header: "Type", cell: (row) => row.category },
                      { header: "Status", cell: (row) => <StatusBadge status={row.status} /> },
                      { header: "Submitted", cell: (row) => formatDateTime(row.created_at) },
                      {
                        header: "Action",
                        cell: (row) => (
                          <Button variant="secondary" onClick={() => void openRequest(row.id)}>
                            {selectedId === row.id ? "Viewing" : "Review"}
                          </Button>
                        ),
                      },
                    ]}
                  />
                  <Pagination
                    total={page.total}
                    limit={page.limit}
                    offset={page.offset}
                    onChange={setOffset}
                  />
                </div>
              )
            }
          </ResourceView>
        </Section>

        {selectedId !== null && (
          <Card title={detail ? `Request ${detail.reference}` : "Request review"}>
            {detailError && <Notice tone="error">{detailError}</Notice>}
            {detail && (
              <div className="space-y-4 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={detail.status} />
                  <Badge tone="grey">{detail.category}</Badge>
                </div>
                <div className="rounded-control bg-surface-muted px-3 py-2 text-xs text-secondary">
                  Requester:{" "}
                  <span className="font-medium text-heading">
                    {[detail.requester.first_name, detail.requester.last_name]
                      .filter(Boolean)
                      .join(" ") || `User #${detail.requester.user_id}`}
                  </span>
                  {detail.requester.login_email && ` (${detail.requester.login_email})`}
                </div>
                <p className="whitespace-pre-wrap text-primary">{detail.details}</p>

                <div className="space-y-2 border-t border-line pt-3">
                  <p className="font-medium text-heading">History</p>
                  <ul className="space-y-2">
                    {detail.history.map((ev, idx) => (
                      <li key={idx} className="rounded-control bg-surface-muted px-3 py-2 text-xs">
                        <span className="font-medium text-heading">{ev.to_status}</span>
                        {" · "}
                        <span className="text-secondary">
                          {ev.actor_type} · {formatDateTime(ev.occurred_at)}
                        </span>
                        {ev.note && <p className="mt-1 text-primary">{ev.note}</p>}
                      </li>
                    ))}
                  </ul>
                </div>

                {can("privacy_request.manage") && OPEN_STATUSES.has(detail.status) && (
                  <form onSubmit={handleTransition} className="space-y-3 border-t border-line pt-4">
                    <FormField label="Next status">
                      {(props) => (
                        <Select
                          {...props}
                          value={toStatus}
                          onChange={(e) => setToStatus(e.target.value as TransitionStatus)}
                        >
                          <option value="IN_REVIEW">In review</option>
                          <option value="AWAITING_REQUESTER">Awaiting requester</option>
                          <option value="RESOLVED">Resolved</option>
                          <option value="REJECTED">Rejected</option>
                        </Select>
                      )}
                    </FormField>
                    <FormField
                      label="Handler note"
                      error={noteError}
                      hint="Required for Awaiting requester, Resolved, or Rejected."
                    >
                      {(props) => (
                        <Textarea
                          {...props}
                          rows={3}
                          maxLength={2000}
                          value={note}
                          onChange={(e) => {
                            setNote(e.target.value);
                            setNoteError(undefined);
                          }}
                        />
                      )}
                    </FormField>
                    <ActionError failure={transition.failure} />
                    <Button type="submit" variant="primary" disabled={transition.pending}>
                      {transition.pending ? "Updating…" : "Update status"}
                    </Button>
                  </form>
                )}
              </div>
            )}
          </Card>
        )}
      </div>
    </RequirePermission>
  );
}
