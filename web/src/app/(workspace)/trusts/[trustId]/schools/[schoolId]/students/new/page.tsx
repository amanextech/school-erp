import { Suspense } from "react";
import type { Metadata } from "next";

import { LoadingState } from "@/design-system";
import { StudentCreate } from "@/components/students/student-create";

export const metadata: Metadata = { title: "Register student" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState label="Loading" />}>
      <StudentCreate />
    </Suspense>
  );
}
