import type { ReactNode } from "react";

import { Badge, Callout, PageHeading, buttonProps } from "@/components/platform/ui";

export type LegalDocumentStatus = "PUBLISHED" | "DRAFT" | "UNPUBLISHED";

export interface LegalPageLayoutProps {
  title: string;
  /** Version identifier, e.g. "v1.0". */
  version?: string | null;
  /** Effective date display value. */
  effectiveDate?: string | null;
  /** Language code reported by the published version. */
  language?: string | null;
  /** Publication status. Draft/unpublished states display clear non-live indicators. */
  status?: LegalDocumentStatus;
  /** Return navigation destination. */
  backHref?: string;
  backLabel?: string;
  /** Async loading / availability state. */
  state?: "ready" | "loading" | "unavailable" | "error";
  unavailableTitle?: string;
  unavailableMessage?: string;
  errorTitle?: string;
  errorMessage?: string;
  onRetry?: () => void;
  /** Optional slot for version history or language switcher in FE-02. */
  aside?: ReactNode;
  children?: ReactNode;
}

function statusBadge(status: LegalDocumentStatus) {
  if (status === "DRAFT") return <Badge tone="orange">Draft — Not Published</Badge>;
  if (status === "UNPUBLISHED") return <Badge tone="grey">Unpublished</Badge>;
  return <Badge tone="green">Published</Badge>;
}

/**
 * Reusable layout for future public legal document pages (FE-02).
 *
 * Provides responsive reading width, accessible typography, version/effective-date
 * metadata, return navigation, and loading/unavailable/error/draft states.
 */
export function LegalPageLayout({
  title,
  version,
  effectiveDate,
  language,
  status = "PUBLISHED",
  backHref = "/",
  backLabel = "Back to home",
  state = "ready",
  unavailableTitle = "Document not yet published",
  unavailableMessage = "This legal document is not currently available.",
  errorTitle = "Unable to load document",
  errorMessage = "We could not load this legal document right now. Please try again.",
  onRetry,
  aside,
  children,
}: LegalPageLayoutProps) {
  const hasMetadata = Boolean(version || effectiveDate || language);
  // GROUP-B-LEGAL-AND-UX-001: the shared VEENAKSHARA heading (orange accent bar) and panel,
  // with the return action top-right as on every Platform page.
  const heading = <PageHeading title={title} back={{ href: backHref, label: backLabel }} />;

  return (
    <article data-testid="legal-page-layout" className="pa-legal-article">
      {state === "loading" && (
        <>
          {heading}
          <section className="pa-panel">
            <p className="pa-muted" role="status" aria-live="polite" aria-label={`Loading ${title}`}>
              Loading {title}…
            </p>
          </section>
        </>
      )}

      {state === "unavailable" && (
        <>
          {heading}
          <section className="pa-panel">
            <p className="pa-legal-status">
              <Badge tone="grey">Unpublished</Badge>
            </p>
            <h2 className="pa-legal-empty-title">{unavailableTitle}</h2>
            <p>{unavailableMessage}</p>
          </section>
        </>
      )}

      {state === "error" && (
        <>
          {heading}
          <Callout tone="error" role="alert">
            <strong>{errorTitle}.</strong> {errorMessage}
            {onRetry && (
              <>
                {" "}
                <button type="button" {...buttonProps("link")} onClick={onRetry}>
                  Try again
                </button>
              </>
            )}
          </Callout>
        </>
      )}

      {state === "ready" && (
        <>
          {heading}

          {status === "DRAFT" && (
            <Callout tone="warning">
              This is an unpublished draft and is not an active legal policy.
            </Callout>
          )}

          {status === "UNPUBLISHED" && <Callout>This document is not currently published.</Callout>}

          <section className="pa-panel pa-legal-doc" aria-label={title}>
            <div className="pa-legal-meta-row">
              <span className="pa-legal-status">{statusBadge(status)}</span>
              {hasMetadata && (
                <dl className="pa-legal-meta">
                  {version && (
                    <div>
                      <dt>Version:</dt>
                      <dd>{version}</dd>
                    </div>
                  )}
                  {effectiveDate && (
                    <div>
                      <dt>Effective date:</dt>
                      <dd>{effectiveDate}</dd>
                    </div>
                  )}
                  {language && (
                    <div>
                      <dt>Language:</dt>
                      <dd className="pa-legal-lang">{language}</dd>
                    </div>
                  )}
                </dl>
              )}
              {aside && <div className="pa-legal-aside">{aside}</div>}
            </div>

            <div className="pa-legal-body">{children}</div>
          </section>
        </>
      )}
    </article>
  );
}
