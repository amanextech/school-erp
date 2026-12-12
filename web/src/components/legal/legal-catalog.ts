/**
 * Public legal document catalogue (docs/PRIVACY-AND-DATA-PROTECTION.md §3).
 */

export type PublicLegalDocumentCode =
  | "PRIVACY_POLICY"
  | "TERMS_OF_SERVICE"
  | "COOKIE_POLICY"
  | "DATA_COLLECTION_NOTICE"
  | "DATA_RIGHTS_GRIEVANCE_POLICY"
  | "SECURITY_PRIVACY_STATEMENT"
  | "ACCEPTABLE_USE_POLICY";

export interface LegalFooterDocument {
  code: PublicLegalDocumentCode;
  slug: string;
  /** Compact label for footer navigation. */
  label: string;
  /** Full document title for legal document pages. */
  title: string;
  href: string;
  /** Whether the document is included in the compact authenticated footer. */
  essential?: boolean;
}

export const PUBLIC_LEGAL_DOCUMENTS: readonly LegalFooterDocument[] = [
  {
    code: "PRIVACY_POLICY",
    slug: "privacy-policy",
    label: "Privacy Policy",
    title: "Privacy Policy",
    href: "/legal/privacy-policy",
    essential: true,
  },
  {
    code: "TERMS_OF_SERVICE",
    slug: "terms-of-service",
    label: "Terms of Service",
    title: "Terms of Service",
    href: "/legal/terms-of-service",
    essential: true,
  },
  {
    code: "COOKIE_POLICY",
    slug: "cookie-policy",
    label: "Cookie Policy",
    title: "Cookie Policy",
    href: "/legal/cookie-policy",
    essential: true,
  },
  {
    code: "DATA_COLLECTION_NOTICE",
    slug: "data-collection-notice",
    label: "Data Collection Notice",
    title: "Personal Data Collection Notice",
    href: "/legal/data-collection-notice",
  },
  {
    code: "DATA_RIGHTS_GRIEVANCE_POLICY",
    slug: "data-rights-and-grievance",
    label: "Data Rights & Grievance",
    title: "Data Rights & Grievance Policy",
    href: "/legal/data-rights-and-grievance",
    essential: true,
  },
  {
    code: "SECURITY_PRIVACY_STATEMENT",
    slug: "security-and-privacy",
    label: "Security & Privacy",
    title: "Security & Privacy Statement",
    href: "/legal/security-and-privacy",
  },
  {
    code: "ACCEPTABLE_USE_POLICY",
    slug: "acceptable-use-policy",
    label: "Acceptable Use Policy",
    title: "Acceptable Use Policy",
    href: "/legal/acceptable-use-policy",
  },
] as const;

export function findLegalDocumentBySlug(slug: string): LegalFooterDocument | undefined {
  return PUBLIC_LEGAL_DOCUMENTS.find((doc) => doc.slug === slug);
}

export function findLegalDocumentByCode(code: string): LegalFooterDocument | undefined {
  return PUBLIC_LEGAL_DOCUMENTS.find((doc) => doc.code === code);
}

export const LEGAL_OWNER_NAME = "AMANEX Tech Services LLP";
