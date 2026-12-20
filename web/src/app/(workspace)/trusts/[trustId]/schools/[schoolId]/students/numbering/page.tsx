import { Suspense } from "react";
import type { Metadata } from "next";

import { LoadingState } from "@/design-system";
import { NumberingRegistries } from "@/components/students/student-numbering";

export const metadata: Metadata = { title: "Student numbering" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState label="Loading" />}>
      <NumberingRegistries />
    </Suspense>
  );
}
