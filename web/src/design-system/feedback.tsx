import type { ReactNode } from "react";

import { Button } from "./button";

const TONES = {
  green: "bg-success-tint text-success",
  grey: "bg-neutral-tint text-neutral-ink",
  amber: "bg-warning-tint text-warning",
  red: "bg-danger-tint text-danger",
  blue: "bg-info-tint text-info-ink",
};

export type BadgeTone = keyof typeof TONES;

export function Badge({ tone = "grey", children }: { tone?: BadgeTone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex w-fit self-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

/** Record states shared by every module. Add new states here, not on a page. */
const STATUS: Record<string, [BadgeTone, string]> = {
  ACTIVE: ["green", "Active"],
  INACTIVE: ["grey", "Inactive"],
  SUSPENDED: ["amber", "Suspended"],
  REVOKED: ["grey", "Removed"],
  PENDING: ["amber", "Pending"],
  ACCEPTED: ["green", "Accepted"],
  WITHDRAWN: ["grey", "Withdrawn"],
  EXPIRED: ["grey", "Expired"],
  SCHEDULED: ["blue", "Scheduled"],
  APPROVED: ["green", "Approved"],
  REJECTED: ["red", "Rejected"],
  CANCELLED: ["grey", "Cancelled"],
  COMPLETE: ["green", "Complete"],
};

export function StatusBadge({ status }: { status: string }) {
  const [tone, label] = STATUS[status] ?? ["grey", status];
  return <Badge tone={tone}>{label}</Badge>;
}

export function Notice({
  tone = "info",
  children,
}: {
  tone?: "info" | "success" | "warning" | "error";
  children: ReactNode;
}) {
  const styles = {
    info: "on-surface border-l-heading bg-surface text-primary",
    success: "border-l-success bg-success-tint text-success",
    warning: "border-l-warning bg-warning-tint text-warning",
    error: "border-l-danger bg-danger-tint text-danger",
  };
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={`rounded-control border border-line border-l-4 px-4 py-3 text-sm leading-6 ${styles[tone]}`}
    >
      {children}
    </div>
  );
}

export function LoadingState({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" aria-label={label} className="space-y-2">
      {[0, 1, 2].map((row) => (
        <div key={row} className="h-12 animate-pulse rounded-control bg-surface-muted" />
      ))}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="on-surface rounded-card border border-dashed border-line bg-surface px-6 py-8 text-center">
      <p className="font-semibold text-primary">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-md text-sm text-secondary">{children}</div>}
    </div>
  );
}

export function ErrorState({
  title,
  children,
  onRetry,
  retryLabel = "Try again",
}: {
  title: string;
  children?: ReactNode;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  return (
    <div role="alert" className="on-surface rounded-card border border-line bg-surface p-6 shadow-soft">
      <h2 className="font-semibold text-heading">{title}</h2>
      {children && <p className="mt-1 text-sm text-secondary">{children}</p>}
      {onRetry && (
        <Button className="mt-4" onClick={onRetry}>
          {retryLabel}
        </Button>
      )}
    </div>
  );
}
