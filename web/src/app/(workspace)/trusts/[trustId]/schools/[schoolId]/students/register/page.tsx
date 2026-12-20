import { Suspense } from "react";
import type { Metadata } from "next";

import { LoadingState } from "@/design-system";
import { GeneralRegister } from "@/components/students/general-register";

export const metadata: Metadata = { title: "General Register" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState label="Loading" />}>
      <GeneralRegister />
    </Suspense>
  );
}
