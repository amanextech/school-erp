import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import {
  PUBLIC_LEGAL_DOCUMENTS,
  findLegalDocumentBySlug,
} from "@/components/legal/legal-catalog";
import { PublicLegalPage } from "@/components/legal/public-legal-page";
import { LoadingState } from "@/design-system";

export function generateStaticParams() {
  return PUBLIC_LEGAL_DOCUMENTS.map((doc) => ({ slug: doc.slug }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const doc = findLegalDocumentBySlug(slug);
  return { title: doc ? doc.title : "Legal document" };
}

export default function LegalDocumentPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  return (
    <Suspense fallback={<LoadingState label="Loading legal document" />}>
      <LegalDocumentLoader params={params} />
    </Suspense>
  );
}

async function LegalDocumentLoader({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const doc = findLegalDocumentBySlug(slug);
  if (!doc) notFound();
  return <PublicLegalPage document={doc} />;
}
