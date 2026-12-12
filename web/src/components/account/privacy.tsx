"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { findLegalDocumentByCode } from "@/components/legal/legal-catalog";
import {
  Badge,
  Button,
  Card,
  Checkbox,
  ConfirmationDialog,
  DataTable,
  EmptyState,
  FormField,
  Notice,
  Section,
  Select,
  StatusBadge,
  Textarea,
  linkClass,
} from "@/design-system";
import {
  confirmAccountLegalAcceptances,
  getAccountLegalStatus,
  getAccountPrivacyRequest,
  grantAccountConsent,
  listAccountConsentHistory,
  listAccountConsents,
  listAccountPrivacyRequests,
  listProcessingPurposes,
  replyToAccountPrivacyRequest,
  submitAccountPrivacyRequest,
  withdrawAccountConsent,
  withdrawAccountPrivacyRequest,
  type ConsentHistoryItem,
  type ConsentStatus,
  type LegalAcceptanceIn,
  type PrivacyProcessingContext,
  type PrivacyRequestCategory,
  type PrivacyRequestDetail,
  type PrivacyRequestSummary,
} from "@/lib/api/legal";
import { formatDate, formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

const REQUEST_CATEGORIES: { value: PrivacyRequestCategory; label: string; hint: string }[] = [
  { value: "ACCESS", label: "Access my data", hint: "Request a summary of personal data held for your account." },
  { value: "CORRECTION", label: "Correct inaccurate data", hint: "Ask to correct inaccurate or misleading personal data." },
  { value: "COMPLETION_UPDATE", label: "Complete or update data", hint: "Ask to complete incomplete personal data or update records." },
  { value: "ERASURE", label: "Erasure request", hint: "Request erasure where no legal retention obligation applies. Records a formal decision; nothing is deleted automatically." },
  { value: "CONSENT", label: "Consent inquiry", hint: "Ask about consent records or processing permissions." },
  { value: "GRIEVANCE", label: "Grievance / complaint", hint: "Raise a privacy or data-protection grievance for review." },
  { value: "NOMINATION", label: "Nomination request", hint: "Submit a nomination inquiry. Statutory nomination workflows remain subject to legal review." },
];

const CONSENT_BADGE: Record<ConsentStatus["status"], ["green" | "grey" | "amber", string]> = {
  GRANTED: ["green", "Granted"],
  WITHDRAWN: ["amber", "Withdrawn"],
  NOT_GIVEN: ["grey", "Not given"],
};

const OPEN_REQUEST_STATUSES = new Set(["SUBMITTED", "IN_REVIEW", "AWAITING_REQUESTER"]);

function makeRequestKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(36).slice(2, 10).padEnd(16, "0")}`.slice(0, 36);
}

export function AccountPrivacy() {
  return (
    <div className="space-y-8">
      <LegalNoticesSection />
      <ConsentPreferencesSection />
      <DataRightsSection />
    </div>
  );
}

function LegalNoticesSection() {
  const { resource, reload, retry } = useResource(
    () => getAccountLegalStatus(),
    "privacy-legal-status",
  );
  const [checked, setChecked] = useState<Record<number, boolean>>({});
  const [saved, setSaved] = useState(false);
  const { pending, failure, run, clear } = useAction();

  return (
    <Section
      title="Legal notices and terms"
      description="Your recorded acknowledgements and Terms of Service acceptance."
    >
      <ResourceView resource={resource} onRetry={retry} label="Loading legal status">
        {(status) => {
          const pendingDocs = status.documents.filter(
            (d) => d.action_required && d.current_version !== null,
          );
          const selected: LegalAcceptanceIn[] = pendingDocs
            .filter((d) => d.current_version && checked[d.current_version.id])
            .map((d) => ({ document_version_id: d.current_version!.id, action: d.action }));

          async function confirmSelected() {
            if (selected.length === 0) return;
            clear();
            setSaved(false);
            const res = await run(() => confirmAccountLegalAcceptances(selected));
            if (res?.ok) {
              setChecked({});
              setSaved(true);
              await reload();
            }
          }

          return (
            <Card>
              <div className="space-y-4">
                {saved && <Notice tone="success">Legal confirmations recorded.</Notice>}
                <div className="divide-y divide-line">
                  {status.documents.map((doc) => {
                    const meta = findLegalDocumentByCode(doc.document_code);
                    const ver = doc.current_version;
                    const title = ver?.title ?? meta?.title ?? doc.document_code;
                    return (
                      <div
                        key={doc.document_code}
                        className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
                      >
                        <div className="min-w-0 space-y-0.5">
                          <div className="flex flex-wrap items-center gap-2">
                            {meta ? (
                              <Link href={meta.href} className={linkClass}>
                                {title}
                              </Link>
                            ) : (
                              <span className="font-medium text-heading">{title}</span>
                            )}
                            {ver && (
                              <span className="text-xs text-secondary">({ver.version_label})</span>
                            )}
                          </div>
                          <p className="text-xs text-secondary">
                            {doc.last_confirmed_at
                              ? `Last confirmed ${formatDate(doc.last_confirmed_at)}`
                              : "Not yet confirmed"}
                            {doc.reason === "MATERIAL_CHANGE" && " · Updated since last confirmation"}
                          </p>
                        </div>
                        <Badge tone={doc.confirmed_current ? "green" : doc.action_required ? "amber" : "grey"}>
                          {doc.confirmed_current
                            ? doc.action === "ACCEPTED"
                              ? "Accepted"
                              : "Acknowledged"
                            : ver
                              ? "Action required"
                              : "Not published"}
                        </Badge>
                      </div>
                    );
                  })}
                </div>

                {pendingDocs.length > 0 && (
                  <div className="space-y-2 border-t border-line pt-4">
                    {pendingDocs.map((doc) => {
                      const ver = doc.current_version!;
                      const meta = findLegalDocumentByCode(doc.document_code);
                      const verb =
                        doc.action === "ACCEPTED"
                          ? "I accept the"
                          : "I acknowledge that I have been shown the";
                      return (
                        <Checkbox
                          key={ver.id}
                          checked={!!checked[ver.id]}
                          onChange={(e) =>
                            setChecked((prev) => ({ ...prev, [ver.id]: e.target.checked }))
                          }
                        >
                          {verb} {ver.title || meta?.title || doc.document_code} ({ver.version_label})
                        </Checkbox>
                      );
                    })}
                    <ActionError failure={failure} />
                    <Button
                      variant="primary"
                      disabled={pending || selected.length === 0}
                      onClick={() => void confirmSelected()}
                    >
                      {pending ? "Confirming…" : "Confirm selected"}
                    </Button>
                  </div>
                )}
              </div>
            </Card>
          );
        }}
      </ResourceView>
    </Section>
  );
}

function ConsentPreferencesSection() {
  const consents = useResource(() => listAccountConsents(), "account-consents");
  const purposes = useResource(() => listProcessingPurposes(), "legal-purposes");
  const history = useResource(() => listAccountConsentHistory(), "account-consent-history");
  const { pending, failure, run, clear } = useAction();
  const [message, setMessage] = useState<string | null>(null);
  const [withdrawing, setWithdrawing] = useState<ConsentStatus | null>(null);

  async function grant(item: ConsentStatus) {
    if (!item.current_notice_version_id) return;
    clear();
    setMessage(null);
    const res = await run(() =>
      grantAccountConsent(item.purpose_code, item.current_notice_version_id!),
    );
    if (res?.ok) {
      setMessage(`Consent granted for ${item.purpose_code}.`);
      await Promise.all([consents.reload(), history.reload()]);
    }
  }

  async function confirmWithdraw() {
    if (!withdrawing) return;
    const target = withdrawing;
    setWithdrawing(null);
    clear();
    setMessage(null);
    const res = await run(() => withdrawAccountConsent(target.purpose_code));
    if (res?.ok) {
      setMessage(
        `Consent withdrawn for ${target.purpose_code}. Future consent-based processing will stop; historical records remain intact.`,
      );
      await Promise.all([consents.reload(), history.reload()]);
    }
  }

  const nonConsentPurposes =
    purposes.resource.state === "ready"
      ? purposes.resource.data.items.filter((p) => !p.consent_required)
      : [];

  return (
    <Section
      title="Processing purposes and consent preferences"
      description="Manage optional consent-based processing separately from mandatory service and legal processing."
    >
      <div className="space-y-4">
        {message && <Notice tone="success">{message}</Notice>}
        <ActionError failure={failure} />

        <ResourceView resource={consents.resource} onRetry={consents.retry} label="Loading consents">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No consent-based purposes configured">
                There are currently no optional or consent-based processing purposes requiring your
                preference.
              </EmptyState>
            ) : (
              <Card title="Consent-based purposes">
                <div className="divide-y divide-line">
                  {data.items.map((item) => {
                    const [tone, label] = CONSENT_BADGE[item.status];
                    const canGrant =
                      item.status !== "GRANTED" && item.current_notice_version_id !== null;
                    const canWithdraw = item.status === "GRANTED";
                    return (
                      <div
                        key={item.purpose_code}
                        className="flex flex-wrap items-start justify-between gap-4 py-3 first:pt-0 last:pb-0"
                      >
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium text-heading">{item.purpose_code}</span>
                            <Badge tone={tone}>{label}</Badge>
                            <Badge tone={item.optional ? "blue" : "grey"}>
                              {item.optional ? "Optional" : "Required"}
                            </Badge>
                            {item.notice_updated && <Badge tone="amber">Notice updated</Badge>}
                          </div>
                          <p className="text-sm text-primary">{item.description}</p>
                          <p className="text-xs text-secondary">
                            {item.changed_at
                              ? `Updated ${formatDateTime(item.changed_at)}`
                              : "No consent decision recorded."}
                          </p>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <Button
                            variant="primary"
                            disabled={pending || !canGrant}
                            onClick={() => void grant(item)}
                          >
                            Grant
                          </Button>
                          <Button
                            variant="secondary"
                            disabled={pending || !canWithdraw}
                            onClick={() => setWithdrawing(item)}
                          >
                            Withdraw
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </Card>
            )
          }
        </ResourceView>

        {nonConsentPurposes.length > 0 && (
          <Card title="Mandatory service and legal processing (read-only)">
            <p className="mb-3 text-xs text-secondary">
              These purposes operate under service, legal, or institutional bases rather than
              optional consent and cannot be toggled here.
            </p>
            <div className="divide-y divide-line">
              {nonConsentPurposes.map((p) => (
                <div key={p.purpose_code} className="space-y-1 py-3 first:pt-0 last:pb-0 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-heading">{p.purpose_code}</span>
                    <Badge tone="grey">{p.processing_context}</Badge>
                    <Badge tone="grey">{p.legal_basis}</Badge>
                  </div>
                  <p className="text-primary">{p.description}</p>
                  {p.data_categories.length > 0 && (
                    <p className="text-xs text-secondary">
                      Categories: {p.data_categories.join(", ")}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </Card>
        )}

        <ResourceView
          resource={history.resource}
          onRetry={history.retry}
          label="Loading consent history"
        >
          {(data) =>
            data.items.length > 0 ? (
              <Card title="Consent history (read-only)">
                <DataTable
                  label="Consent history"
                  rows={data.items}
                  rowKey={(row: ConsentHistoryItem) =>
                    `${row.purpose_code}-${row.occurred_at}-${row.notice_version_id}`
                  }
                  columns={[
                    { header: "Purpose", cell: (row) => row.purpose_code },
                    {
                      header: "Event",
                      cell: (row) => (
                        <Badge tone={row.event_type === "GRANTED" ? "green" : "amber"}>
                          {row.event_type}
                        </Badge>
                      ),
                    },
                    { header: "Context", cell: (row) => row.context },
                    { header: "Notice version", cell: (row) => `#${row.notice_version_id}` },
                    { header: "Recorded", cell: (row) => formatDateTime(row.occurred_at) },
                  ]}
                />
              </Card>
            ) : null
          }
        </ResourceView>
      </div>

      {withdrawing && (
        <ConfirmationDialog
          title="Withdraw consent"
          confirmLabel="Withdraw consent"
          danger
          pending={pending}
          onClose={() => setWithdrawing(null)}
          onConfirm={() => void confirmWithdraw()}
        >
          <p>
            Withdrawing consent for <strong>{withdrawing.purpose_code}</strong> stops future
            consent-based processing for this purpose. It does not delete existing records or
            remove historical audit logs.
          </p>
        </ConfirmationDialog>
      )}
    </Section>
  );
}

function DataRightsSection() {
  const { me } = useAccess();
  const activeMemberships = (me?.memberships ?? []).filter(
    (m) => m.membership_status === "ACTIVE",
  );
  const requests = useResource(() => listAccountPrivacyRequests(), "account-privacy-requests");

  const [category, setCategory] = useState<PrivacyRequestCategory>("ACCESS");
  const [context, setContext] = useState<PrivacyProcessingContext>("PLATFORM_ACCOUNT");
  const [orgId, setOrgId] = useState<string>("");
  const [details, setDetails] = useState("");
  const [requestKey, setRequestKey] = useState<string>(() => makeRequestKey());
  const [formError, setFormError] = useState<string | undefined>();
  const [submittedRef, setSubmittedRef] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<PrivacyRequestDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [replyNote, setReplyNote] = useState("");
  const [withdrawingReq, setWithdrawingReq] = useState<PrivacyRequestDetail | null>(null);

  const submitAction = useAction();
  const detailAction = useAction();

  async function openDetail(id: number) {
    setSelectedId(id);
    setDetailError(null);
    const res = await getAccountPrivacyRequest(id);
    if (res.ok) {
      setDetail(res.data);
    } else {
      setDetail(null);
      setDetailError(res.message);
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = details.trim();
    if (!trimmed) {
      setFormError("Describe your request before submitting.");
      return;
    }
    if (context === "INSTITUTIONAL" && !orgId) {
      setFormError("Select the organization for your institutional request.");
      return;
    }
    setFormError(undefined);
    setSubmittedRef(null);
    const res = await submitAction.run(() =>
      submitAccountPrivacyRequest({
        category,
        processing_context: context,
        organization_id: context === "INSTITUTIONAL" ? Number(orgId) : null,
        details: trimmed,
        request_key: requestKey,
      }),
    );
    if (res?.ok) {
      setSubmittedRef(res.data.reference);
      setDetails("");
      setRequestKey(makeRequestKey());
      await requests.reload();
      await openDetail(res.data.id);
    }
  }

  async function handleReply(event: FormEvent) {
    event.preventDefault();
    if (!detail || !replyNote.trim()) return;
    const res = await detailAction.run(() =>
      replyToAccountPrivacyRequest(detail.id, replyNote.trim(), detail.row_version),
    );
    if (res?.ok) {
      setReplyNote("");
      await Promise.all([requests.reload(), openDetail(detail.id)]);
    }
  }

  async function confirmWithdrawRequest() {
    if (!withdrawingReq) return;
    const target = withdrawingReq;
    setWithdrawingReq(null);
    const res = await detailAction.run(() =>
      withdrawAccountPrivacyRequest(target.id, target.row_version),
    );
    if (res?.ok) {
      await Promise.all([requests.reload(), openDetail(target.id)]);
    }
  }

  const selectedCat = REQUEST_CATEGORIES.find((c) => c.value === category)!;

  return (
    <Section
      title="Data-rights and grievance requests"
      description="Submit and track requests concerning your own personal data."
    >
      <div className="space-y-4">
        <Card title="Submit a request">
          <form onSubmit={handleSubmit} noValidate className="space-y-4">
            {submittedRef && (
              <Notice tone="success">
                Request submitted. Reference: <strong>{submittedRef}</strong>.
              </Notice>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label="Request type" hint={selectedCat.hint}>
                {(props) => (
                  <Select
                    {...props}
                    value={category}
                    onChange={(e) => setCategory(e.target.value as PrivacyRequestCategory)}
                  >
                    {REQUEST_CATEGORIES.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>

              <FormField label="Context">
                {(props) => (
                  <Select
                    {...props}
                    value={context}
                    onChange={(e) => {
                      const next = e.target.value as PrivacyProcessingContext;
                      setContext(next);
                      if (next === "INSTITUTIONAL" && !orgId && activeMemberships[0]) {
                        setOrgId(String(activeMemberships[0].organization_id));
                      }
                    }}
                  >
                    <option value="PLATFORM_ACCOUNT">VEENAKSHARA Platform Account</option>
                    {activeMemberships.length > 0 && (
                      <option value="INSTITUTIONAL">My Institution / School</option>
                    )}
                  </Select>
                )}
              </FormField>
            </div>

            {context === "INSTITUTIONAL" && activeMemberships.length > 0 && (
              <FormField label="Institution">
                {(props) => (
                  <Select
                    {...props}
                    value={orgId}
                    onChange={(e) => setOrgId(e.target.value)}
                  >
                    {activeMemberships.map((m) => (
                      <option key={m.organization_id} value={m.organization_id}>
                        {m.display_name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            )}

            <FormField
              label="Request details"
              error={formError}
              hint="Provide enough detail for the privacy handler to review your request (up to 2,000 characters)."
            >
              {(props) => (
                <Textarea
                  {...props}
                  rows={4}
                  maxLength={2000}
                  value={details}
                  onChange={(e) => {
                    setDetails(e.target.value);
                    setFormError(undefined);
                  }}
                />
              )}
            </FormField>

            <ActionError failure={submitAction.failure} />
            <Button type="submit" variant="primary" disabled={submitAction.pending}>
              {submitAction.pending ? "Submitting…" : "Submit request"}
            </Button>
          </form>
        </Card>

        <ResourceView
          resource={requests.resource}
          onRetry={requests.retry}
          label="Loading your requests"
        >
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No data-rights requests yet">
                Requests you submit appear here with their reference number and status history.
              </EmptyState>
            ) : (
              <Card title="My requests">
                <DataTable
                  label="My privacy requests"
                  rows={data.items}
                  rowKey={(row: PrivacyRequestSummary) => row.id}
                  columns={[
                    { header: "Reference", cell: (row) => row.reference },
                    { header: "Type", cell: (row) => row.category },
                    { header: "Context", cell: (row) => row.processing_context },
                    { header: "Status", cell: (row) => <StatusBadge status={row.status} /> },
                    { header: "Submitted", cell: (row) => formatDateTime(row.created_at) },
                    {
                      header: "Action",
                      cell: (row) => (
                        <Button variant="secondary" onClick={() => void openDetail(row.id)}>
                          {selectedId === row.id ? "Viewing" : "View"}
                        </Button>
                      ),
                    },
                  ]}
                />
              </Card>
            )
          }
        </ResourceView>

        {selectedId !== null && (
          <Card title={detail ? `Request ${detail.reference}` : "Request details"}>
            {detailError && <Notice tone="error">{detailError}</Notice>}
            {detail && (
              <div className="space-y-4 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={detail.status} />
                  <Badge tone="grey">{detail.category}</Badge>
                  <Badge tone="grey">{detail.processing_context}</Badge>
                </div>
                <p className="whitespace-pre-wrap text-primary">{detail.details}</p>

                <div className="space-y-2 border-t border-line pt-3">
                  <p className="font-medium text-heading">Status history</p>
                  <ul className="space-y-2">
                    {detail.history.map((ev, i) => (
                      <li key={i} className="rounded-control bg-surface-muted px-3 py-2 text-xs">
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

                {detail.status === "AWAITING_REQUESTER" && (
                  <form onSubmit={handleReply} className="space-y-2 border-t border-line pt-3">
                    <FormField label="Reply to handler">
                      {(props) => (
                        <Textarea
                          {...props}
                          rows={3}
                          maxLength={2000}
                          value={replyNote}
                          onChange={(e) => setReplyNote(e.target.value)}
                        />
                      )}
                    </FormField>
                    <Button
                      type="submit"
                      variant="primary"
                      disabled={detailAction.pending || !replyNote.trim()}
                    >
                      Send reply
                    </Button>
                  </form>
                )}

                <ActionError failure={detailAction.failure} />
                {OPEN_REQUEST_STATUSES.has(detail.status) && (
                  <div>
                    <Button
                      variant="subtle"
                      disabled={detailAction.pending}
                      onClick={() => setWithdrawingReq(detail)}
                    >
                      Withdraw request
                    </Button>
                  </div>
                )}
              </div>
            )}
          </Card>
        )}
      </div>

      {withdrawingReq && (
        <ConfirmationDialog
          title="Withdraw privacy request"
          confirmLabel="Withdraw request"
          danger
          pending={detailAction.pending}
          onClose={() => setWithdrawingReq(null)}
          onConfirm={() => void confirmWithdrawRequest()}
        >
          <p>
            Withdraw request <strong>{withdrawingReq.reference}</strong>? This closes the request
            and cannot be reopened.
          </p>
        </ConfirmationDialog>
      )}
    </Section>
  );
}
