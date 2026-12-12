"use client";

import { PlatformFooter } from "@/components/platform/shell";

import {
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
  /** Open legal links in a separate browser tab (default true across all workspaces). */
  openInNewTab?: boolean;
}

/**
 * Reusable VEENAKSHARA legal footer.
 *
 * Reuses the approved PlatformFooter visual treatment (navy background, VEENAKSHARA
 * emblem, English and Devanagari branding, AMANEX attribution, and copyright) without
 * copying the Platform Administration workspace label into unrelated workspaces.
 */
export function LegalFooter({
  variant = "public",
  documents = PUBLIC_LEGAL_DOCUMENTS,
  year,
  openInNewTab = true,
}: LegalFooterProps) {
  const items =
    variant === "authenticated"
      ? documents.filter((doc) => doc.essential)
      : documents;

  return (
    <PlatformFooter
      variant={variant}
      subtitle={null}
      from={variant === "authenticated" ? "institutional" : null}
      documents={items}
      year={year}
      openInNewTab={openInNewTab}
      navLabel={variant === "authenticated" ? "Essential legal links" : "Legal policies and notices"}
    />
  );
}
