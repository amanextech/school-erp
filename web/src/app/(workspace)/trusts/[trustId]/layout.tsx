import { Suspense } from "react";

import { TrustShell } from "@/components/trusts/trust-shell";
import { LoadingState } from "@/design-system";

// The Trust is only known at request time, so the shell needs a Suspense boundary.
export default function Layout({ children }: LayoutProps<"/trusts/[trustId]">) {
  return (
    <Suspense fallback={<LoadingState label="Loading Trust" />}>
      <TrustShell>{children}</TrustShell>
    </Suspense>
  );
}
