import { Suspense } from "react";
import type { Metadata } from "next";

import { LoadingState } from "@/design-system";
import { DuplicateCases } from "@/components/students/duplicate-cases";

export const metadata: Metadata = { title: "Duplicate review" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState label="Loading" />}>
      <DuplicateCases />
    </Suspense>
  );
}
