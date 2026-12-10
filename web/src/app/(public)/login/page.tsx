import type { Metadata } from "next";
import { Suspense } from "react";

import { Login } from "@/components/auth/login";
import { LoadingState } from "@/design-system";

export const metadata: Metadata = { title: "Sign in · School ERP" };

// Rendered per visitor; nothing here is shared between people.
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<LoadingState />}>
      <Login />
    </Suspense>
  );
}
