"use client";

/**
 * Building blocks for the Platform Administration pages (PLATFORM-ADMIN-UI-013), matching
 * the approved mockups. Pure presentation: no data access here.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { ConfirmationDialog } from "@/design-system";
import type { ApiFailure } from "@/lib/api/client";

import { Icon, type IconName, type IconTone } from "./icons";

export function PageHeading({
  title,
  description,
  action,
  crumbs,
  back,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  crumbs?: { href?: string; label: string }[];
  /**
   * GROUP-A-UI-FIX-001: the explicit parent route, shown top-right beside the heading. An
   * ordinary link, so the browser's own Back button keeps working as usual.
   */
  back?: { href: string; label: string; ariaLabel?: string; variant?: ButtonVariant };
}) {
  return (
    <>
      {crumbs && (
        <nav aria-label="Breadcrumb" className="pa-breadcrumbs">
          {crumbs.map((crumb, index) => (
            <span key={crumb.label}>
              {index > 0 && <span aria-hidden="true"> › </span>}
              {crumb.href ? (
                <Link href={crumb.href}>{crumb.label}</Link>
              ) : (
                <span aria-current="page">{crumb.label}</span>
              )}
            </span>
          ))}
        </nav>
      )}
      <div className="pa-page-heading">
        <div>
          <div className="pa-page-title">
            <i className="pa-accent-bar" aria-hidden="true" />
            <h1>{title}</h1>
          </div>
          {description && <p>{description}</p>}
        </div>
        {(back || action) && (
          <div className="pa-heading-actions">
            {back && (
              <Link
                href={back.href}
                {...buttonProps(back.variant ?? "secondary")}
                className={`${buttonProps(back.variant ?? "secondary").className} pa-back-link`}
                data-testid="page-back"
                aria-label={back.ariaLabel}
              >
                <span aria-hidden="true">←</span> {back.label}
              </Link>
            )}
            {action}
          </div>
        )}
      </div>
    </>
  );
}

export function Panel({
  title,
  icon = "checklist",
  action,
  children,
  testId,
}: {
  title: string;
  icon?: IconName;
  action?: ReactNode;
  children: ReactNode;
  testId?: string;
}) {
  const id = useId();
  return (
    <section className="pa-panel" aria-labelledby={id} data-testid={testId}>
      <div className="pa-panel-head">
        <h2 id={id}>
          <Icon name={icon} />
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export interface MetricItem {
  label: string;
  icon: IconName;
  tone: IconTone;
  /** `null`: no API reports this number, so none is shown. */
  value: number | null;
  note?: string;
}

/** Metric cards. A metric no API provides shows "—" and says so; nothing is estimated. */
export function Metrics({ items }: { items: MetricItem[] }) {
  return (
    <div className="pa-metrics" data-count={items.length}>
      {items.map((item) => (
        <article key={item.label} className="pa-metric" data-testid="platform-metric">
          <span className={`pa-soft-icon pa-c-${item.tone}`}>
            <Icon name={item.icon} />
          </span>
          <span className="pa-metric-num" aria-hidden={item.value === null}>
            {item.value ?? "—"}
          </span>
          <span className="pa-metric-label">{item.label}</span>
          {(item.value === null || item.note) && (
            <span className="pa-metric-note">{item.note ?? "Not available from current APIs"}</span>
          )}
        </article>
      ))}
    </div>
  );
}

export type BadgeTone = "green" | "orange" | "red" | "blue" | "grey";

export function Badge({ tone = "grey", children }: { tone?: BadgeTone; children: ReactNode }) {
  return (
    <span className="pa-badge" data-tone={tone}>
      {children}
    </span>
  );
}

export function Callout({
  tone,
  role,
  children,
}: {
  tone?: "success" | "error" | "warning";
  role?: "status" | "alert";
  children: ReactNode;
}) {
  const effectiveRole = role ?? (tone === "error" ? "alert" : tone === "success" ? "status" : undefined);
  return (
    <div className="pa-callout" data-tone={tone} role={effectiveRole}>
      {children}
    </div>
  );
}

/**
 * An honest placeholder for a capability the backend does not provide yet. It names what
 * is missing instead of showing sample or invented records.
 */
export function NotAvailable({ children, testId }: { children: ReactNode; testId?: string }) {
  return (
    <div className="pa-callout" data-testid={testId ?? "not-available"}>
      <strong>Not available yet.</strong> {children}
    </div>
  );
}

export function FailureCallout({ failure, onRetry }: { failure: ApiFailure; onRetry?: () => void }) {
  return (
    <Callout tone="error" role="alert">
      {failure.message}
      {failure.correlationId && <span className="pa-tiny"> (Reference: {failure.correlationId})</span>}
      {onRetry && (
        <>
          {" "}
          <button type="button" className="pa-btn" data-variant="link" onClick={onRetry}>
            Try again
          </button>
        </>
      )}
    </Callout>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <p className="pa-muted" role="status" aria-live="polite">
      {label}…
    </p>
  );
}

type ButtonVariant = "primary" | "secondary" | "danger" | "link";

export function buttonProps(variant: ButtonVariant = "secondary") {
  return { className: "pa-btn", "data-variant": variant } as const;
}

/**
 * PRE-COMMIT-HEALTH-001: the one Platform table frame (`pa-table`). Rows are passed as
 * children; with none, one full-width row shows `empty`.
 */
export function DataTable({
  columns,
  empty,
  children,
  testId,
}: {
  columns: string[];
  empty: ReactNode;
  children: ReactNode[];
  testId?: string;
}) {
  return (
    <div className="pa-table-wrap" data-testid={testId}>
      <table className="pa-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column} scope="col">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {children.length ? (
            children
          ) : (
            <tr>
              <td colSpan={columns.length} className="pa-empty">
                {empty}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

/** Previous / Next for an offset-paged list. One page or less shows `summary`, if given. */
export function Pager({
  total,
  offset,
  pageSize,
  onMove,
  summary,
}: {
  total: number;
  offset: number;
  pageSize: number;
  onMove: (offset: number) => void;
  summary?: ReactNode;
}) {
  if (total <= pageSize) return summary ? <p className="pa-muted pa-tiny">{summary}</p> : null;
  const last = Math.min(offset + pageSize, total);
  return (
    <div className="pa-pager">
      <span className="pa-muted">
        Showing {offset + 1}–{last} of {total}
      </span>
      <button type="button" {...buttonProps("secondary")} disabled={offset === 0} onClick={() => onMove(Math.max(0, offset - pageSize))}>
        Previous
      </button>
      <button type="button" {...buttonProps("secondary")} disabled={last >= total} onClick={() => onMove(offset + pageSize)}>
        Next
      </button>
    </div>
  );
}

/** For a screen whose read the signed-in role may not make: refused locally, nothing sent. */
export const notPermitted = () =>
  Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "" });

/** A labelled form control. `children` receives the id and description wiring. */
export function Field({
  label,
  required,
  hint,
  error,
  children,
}: {
  label: string;
  required?: boolean;
  hint?: ReactNode;
  error?: string;
  children: (props: {
    id: string;
    "aria-invalid"?: true;
    "aria-describedby"?: string;
    required?: boolean;
  }) => ReactNode;
}) {
  const id = useId();
  const described = [hint ? `${id}-hint` : null, error ? `${id}-error` : null]
    .filter(Boolean)
    .join(" ");
  return (
    <div className="pa-field">
      <label htmlFor={id}>
        {label} {required && <b aria-hidden="true">*</b>}
      </label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": described || undefined,
        required: required || undefined,
      })}
      {hint && (
        <span id={`${id}-hint`} className="pa-field-hint">
          {hint}
        </span>
      )}
      {error && (
        <span id={`${id}-error`} className="pa-field-error">
          {error}
        </span>
      )}
    </div>
  );
}

/**
 * Accessible tabs (WAI-ARIA tab pattern): arrow keys, Home and End move between tabs.
 * Only the selected panel is rendered, so a hidden tab loads nothing.
 */
export function Tabs<K extends string>({
  label,
  tabs,
  initial,
  children,
}: {
  label: string;
  tabs: { key: K; label: string }[];
  initial?: K;
  children: (selected: K) => ReactNode;
}) {
  const [selected, setSelected] = useState<K>(initial ?? tabs[0].key);
  const base = useId();
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const index = tabs.findIndex((tab) => tab.key === selected);
    const next =
      event.key === "ArrowRight"
        ? (index + 1) % tabs.length
        : event.key === "ArrowLeft"
          ? (index - 1 + tabs.length) % tabs.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? tabs.length - 1
              : null;
    if (next === null) return;
    event.preventDefault();
    setSelected(tabs[next].key);
    refs.current[tabs[next].key]?.focus();
  }

  return (
    <>
      <div className="pa-tabs" role="tablist" aria-label={label} onKeyDown={onKeyDown}>
        {tabs.map((tab) => (
          <button
            key={tab.key}
            ref={(node) => {
              refs.current[tab.key] = node;
            }}
            type="button"
            role="tab"
            className="pa-tab"
            id={`${base}-tab-${tab.key}`}
            aria-selected={tab.key === selected}
            aria-controls={`${base}-panel-${tab.key}`}
            tabIndex={tab.key === selected ? 0 : -1}
            onClick={() => setSelected(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`${base}-panel-${selected}`}
        aria-labelledby={`${base}-tab-${selected}`}
      >
        {children(selected)}
      </div>
    </>
  );
}

/** The wizard's step indicator. Steps are navigated only with Back / Continue. */
export function Stepper({ steps, current }: { steps: string[]; current: number }) {
  return (
    <ol className="pa-stepper" aria-label="Progress">
      {steps.map((step, index) => (
        <li
          key={step}
          className="pa-step"
          aria-current={index === current ? "step" : undefined}
          data-done={index < current}
        >
          <span className="pa-step-bubble" aria-hidden="true">
            {index < current ? "✓" : index + 1}
          </span>
          <span>
            <span className="sr-only">
              Step {index + 1} of {steps.length}
              {index < current ? ", completed" : ""}:{" "}
            </span>
            {step}
          </span>
        </li>
      ))}
    </ol>
  );
}

/**
 * GROUP-A-UI-FIX-001: while `dirty`, leaving the page through any link on it (the heading's
 * Back action, Cancel, the sidebar, the header, the footer) first asks for confirmation, and
 * reloading or closing the tab triggers the browser's own warning. Entered values are never
 * discarded silently. The browser's Back button is not intercepted.
 */
export function useLeaveGuard(dirty: boolean): ReactNode {
  const router = useRouter();
  const [leavingTo, setLeavingTo] = useState<string | null>(null);

  useEffect(() => {
    if (!dirty) return;
    function onClick(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = (event.target as Element | null)?.closest?.("a[href]");
      if (!(link instanceof HTMLAnchorElement)) return;
      if ((link.target && link.target !== "_self") || link.hasAttribute("download")) return;
      const url = new URL(link.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      if (url.pathname === window.location.pathname && url.search === window.location.search) return;
      // Captured before React sees the click, so the link does not navigate on its own.
      event.preventDefault();
      event.stopPropagation();
      setLeavingTo(url.pathname + url.search + url.hash);
    }
    function onBeforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = "";
    }
    document.addEventListener("click", onClick, true);
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      document.removeEventListener("click", onClick, true);
      window.removeEventListener("beforeunload", onBeforeUnload);
    };
  }, [dirty]);

  if (!leavingTo) return null;
  return (
    <ConfirmationDialog
      title="Leave without submitting?"
      confirmLabel="Leave page"
      cancelLabel="Stay on this page"
      danger
      onConfirm={() => {
        const to = leavingTo;
        setLeavingTo(null);
        router.push(to);
      }}
      onClose={() => setLeavingTo(null)}
    >
      <p>
        The details you entered have not been submitted. If you leave now they are discarded,
        and nothing is registered or changed.
      </p>
    </ConfirmationDialog>
  );
}
