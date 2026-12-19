import { Suspense } from "react";
import type { Metadata } from "next";

import { LoadingState } from "@/design-system";
import { StudentList } from "@/components/students/student-list";

export const metadata: Metadata = { title: "Students" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState label="Loading" />}>
      <StudentList />
    </Suspense>
  );
}
