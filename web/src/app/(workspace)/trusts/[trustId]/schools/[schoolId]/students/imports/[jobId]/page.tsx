import { Suspense } from "react";
import type { Metadata } from "next";

import { LoadingState } from "@/design-system";
import { StudentImportJob } from "@/components/students/student-imports";

export const metadata: Metadata = { title: "Student import" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState label="Loading" />}>
      <StudentImportJob />
    </Suspense>
  );
}
