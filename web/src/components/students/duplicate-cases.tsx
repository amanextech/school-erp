"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  EmptyState,
  FormDialog,
  FormField,
  Notice,
  Pagination,
  Section,
  Select,
  Textarea,
  linkClass,
  type BadgeTone,
} from "@/design-system";
import { decideDuplicateCase, listDuplicateCases, type DuplicateCase, type DuplicateOutcome } from "@/lib/api/students";
import { formatDateTime } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { NotPermitted, PERM, useStudentScope } from "./common";

const LIMIT = 20;
const STATUS: Record<string, [BadgeTone, string]> = {
  OPEN: ["amber", "Open"],
  NOT_DUPLICATE: ["green", "Not a duplicate"],
  CONFIRMED_DUPLICATE: ["red", "Confirmed duplicate"],
  WITHDRAWN: ["grey", "Withdrawn"],
};
const OUTCOMES: [DuplicateOutcome, string][] = [
  ["NOT_DUPLICATE", "Not a duplicate"],
  ["CONFIRMED_DUPLICATE", "Confirmed duplicate"],
  ["WITHDRAWN", "Withdraw the case"],
];

export function DuplicateCases() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const [status, setStatus] = useState("OPEN");
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [deciding, setDeciding] = useState<DuplicateCase | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const allowed = valid && can(PERM.duplicateReview);

  const { resource, reload, retry } = useResource(async () => {
    if (!allowed) {
      return { ok: false as const, kind: "forbidden" as const, message: "Your permissions for this school do not include duplicate review." };
    }
    return listDuplicateCases(trust.id, schoolId, status, LIMIT, offset);
  }, `duplicate-cases-${trust.id}-${schoolId}-${allowed}-${status}-${offset}-${version}`);

  if (!allowed) return <NotPermitted>Your permissions for this school do not include duplicate review.</NotPermitted>;

  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb">
        <Link className={linkClass} href={base}>
          ← Back to students
        </Link>
      </nav>
      <Section
        title="Duplicate review"
        description="Cases where two students at this school look alike. A decision is recorded with its reason; no student is merged, changed or deleted."
      >
        {notice && <Notice tone="success">{notice}</Notice>}
        <div className="max-w-xs">
          <FormField label="Show">
            {(props) => (
              <Select
                {...props}
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="OPEN">Open cases</option>
                <option value="NOT_DUPLICATE">Not a duplicate</option>
                <option value="CONFIRMED_DUPLICATE">Confirmed duplicates</option>
                <option value="WITHDRAWN">Withdrawn</option>
                <option value="">All cases</option>
              </Select>
            )}
          </FormField>
        </div>
        <ResourceView resource={resource} onRetry={retry} label="Loading duplicate cases">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No cases">{status === "OPEN" ? "There are no open duplicate cases." : "No case has this status."}</EmptyState>
            ) : (
              <div className="space-y-3">
                <ul className="space-y-3" aria-label="Duplicate cases">
                  {page.items.map((c) => (
                    <li key={c.id} className="space-y-2 rounded-card border border-line bg-surface p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="flex flex-wrap items-center gap-2">
                          <Badge tone={STATUS[c.status]?.[0] ?? "grey"}>{STATUS[c.status]?.[1] ?? c.status}</Badge>
                          <span className="text-sm text-secondary">
                            {c.match_basis === "DOB_AND_NAME" ? "Same name and date of birth" : "Same name"} ·{" "}
                            {Math.round(c.similarity_permille / 10)}% similar
                          </span>
                        </span>
                        {c.status === "OPEN" && <Button onClick={() => setDeciding(c)}>Record decision</Button>}
                      </div>
                      <ul className="grid gap-2 sm:grid-cols-2">
                        {c.students.map((s) => (
                          <li key={s.student_id} className="rounded-control bg-surface-muted p-3 text-sm">
                            <span className="font-semibold text-heading">{s.name}</span>
                            <span className="block text-secondary">
                              Student ID {s.student_id} ·{" "}
                              {s.masked ? `details masked${s.birth_year ? ` (born ${s.birth_year})` : ""}` : s.date_of_birth ? `born ${s.date_of_birth}` : "no date of birth"}
                            </span>
                            {!s.masked && (
                              <Link className={linkClass} href={`${base}/${s.student_id}`}>
                                Open profile
                              </Link>
                            )}
                          </li>
                        ))}
                      </ul>
                      {c.decided_at && (
                        <p className="text-sm text-secondary">
                          Decided {formatDateTime(c.decided_at)}
                          {c.decision_reason ? ` — ${c.decision_reason}` : ""}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
                <Pagination offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
              </div>
            )
          }
        </ResourceView>
      </Section>
      {deciding && (
        <DecisionDialog
          item={deciding}
          onClose={() => setDeciding(null)}
          onDone={() => {
            setDeciding(null);
            setNotice("Decision recorded. No student was merged or changed.");
            setVersion((v) => v + 1);
          }}
          onStale={() => void reload()}
        />
      )}
    </div>
  );
}

function DecisionDialog({
  item,
  onClose,
  onDone,
  onStale,
}: {
  item: DuplicateCase;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [outcome, setOutcome] = useState<DuplicateOutcome>("NOT_DUPLICATE");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | undefined>();

  async function submit() {
    if (!reason.trim()) {
      setError("A reason is required for every decision.");
      return;
    }
    setError(undefined);
    const result = await action.run(() =>
      decideDuplicateCase(trust.id, schoolId, item.id, { expected_row_version: item.row_version, outcome, reason: reason.trim() }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Record decision" submitLabel="Record decision" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <Notice tone="info">
        Confirming a duplicate only records the decision for review. Both student records stay as they are; nothing is merged or deleted.
      </Notice>
      <FormField label="Decision">
        {(props) => (
          <Select {...props} value={outcome} onChange={(e) => setOutcome(e.target.value as DuplicateOutcome)}>
            {OUTCOMES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Reason" error={error}>
        {(props) => <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow reviewing duplicates." onReload={onStale} />
    </FormDialog>
  );
}
