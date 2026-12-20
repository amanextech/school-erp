import { Suspense } from "react";
import type { Metadata } from "next";

import { LoadingState } from "@/design-system";
import { StudentProfile } from "@/components/students/student-profile";

export const metadata: Metadata = { title: "Student" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState label="Loading" />}>
      <StudentProfile />
    </Suspense>
  );
}
