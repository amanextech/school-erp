"use client";

import Link from "next/link";

import { linkClass } from "@/design-system";

/** The stable address of one School document, for requirements, evidence and readiness screens. */
export function documentHref(organizationId: number, schoolId: number, documentId: number) {
  return `/trusts/${organizationId}/schools/${schoolId}/documents/${documentId}`;
}

/** A document named in a history: a link when the server told us its title, otherwise only its number. */
export function DocumentName({ orgId, schoolId, documentId, title }: { orgId: number; schoolId: number; documentId: number; title?: string | null }) {
  if (!title) return <span>{`Document ${documentId} (title not available)`}</span>;
  return (
    <Link className={linkClass} href={documentHref(orgId, schoolId, documentId)}>
      {title}
    </Link>
  );
}
