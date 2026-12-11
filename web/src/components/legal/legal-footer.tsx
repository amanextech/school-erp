"use client";

import Link from "next/link";
import { Fragment, useSyncExternalStore } from "react";

import { linkClass } from "@/design-system";

import {
  LEGAL_OWNER_NAME,
  PUBLIC_LEGAL_DOCUMENTS,
  type LegalFooterDocument,
} from "./legal-catalog";

export type LegalFooterVariant = "public" | "authenticated";

export interface LegalFooterProps {
  variant?: LegalFooterVariant;
  /** Optional document list override. */
  documents?: readonly LegalFooterDocument[];
  /** Optional year override for deterministic testing. */
  year?: number;
}

const FALLBACK_YEAR = 2026;
const subscribeNoop = () => () => {};

/**
 * Reusable VEENAKSHARA legal footer.
 *
 * - `public`: centered legal navigation with subtle dot separators and a centered
 *   copyright line, with compact vertical padding.
 * - `authenticated`: even more compact single-band footer with essential legal
 *   navigation and copyright, never fixed or overlapping content.
 */
export function LegalFooter({
  variant = "public",
  documents = PUBLIC_LEGAL_DOCUMENTS,
  year,
}: LegalFooterProps) {
  const clientYear = useSyncExternalStore(
    subscribeNoop,
    () => new Date().getFullYear(),
    () => FALLBACK_YEAR,
  );
  const resolvedYear = year ?? clientYear;

  const items =
    variant === "authenticated"
      ? documents.filter((doc) => doc.essential)
      : documents;

  if (variant === "authenticated") {
    return (
      <footer
        data-testid="legal-footer"
        data-variant="authenticated"
        className="on-surface border-t border-line bg-surface-muted text-xs text-secondary"
      >
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-1.5 px-4 py-2.5 sm:px-6">
          <p className="text-secondary">
            VEENAKSHARA is a product of {LEGAL_OWNER_NAME}. © {resolvedYear} {LEGAL_OWNER_NAME}. All rights reserved.
          </p>
          <LegalNav label="Essential legal links" items={items} compact />
        </div>
      </footer>
    );
  }

  return (
    <footer
      data-testid="legal-footer"
      data-variant="public"
      className="on-surface border-t border-line bg-surface text-xs text-secondary"
    >
      <div className="mx-auto max-w-6xl space-y-2 px-4 py-4 text-center sm:px-6">
        <LegalNav label="Legal policies and notices" items={items} centered />
        <p className="text-secondary">
          VEENAKSHARA is a product of {LEGAL_OWNER_NAME}.
        </p>
        <p className="text-secondary">
          © {resolvedYear} {LEGAL_OWNER_NAME}. All rights reserved.
        </p>
      </div>
    </footer>
  );
}

function LegalNav({
  label,
  items,
  centered = false,
  compact = false,
}: {
  label: string;
  items: readonly LegalFooterDocument[];
  centered?: boolean;
  compact?: boolean;
}) {
  return (
    <nav
      aria-label={label}
      className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs ${
        centered ? "justify-center" : ""
      }`}
    >
      {items.map((doc, index) => (
        <Fragment key={doc.code}>
          {index > 0 && (
            <span aria-hidden="true" className="select-none text-secondary/60">
              ·
            </span>
          )}
          <Link
            href={doc.href}
            className={`${linkClass} ${compact ? "text-xs" : "text-xs sm:text-[0.8125rem]"}`}
          >
            {doc.label}
          </Link>
        </Fragment>
      ))}
    </nav>
  );
}
