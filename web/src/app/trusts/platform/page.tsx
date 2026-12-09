import type { Metadata } from "next";
import { Suspense } from "react";

import { PlatformAdmin } from "@/components/trusts/platform";
import { RequirePlatformOwner } from "@/components/trusts/require";
import { LoadingState } from "@/design-system";

export const metadata: Metadata = { title: "Platform administration · School ERP" };

// The session gate renders this page only for a signed-in user.
export const instant = false;

export default function Page() {
  return (
    <RequirePlatformOwner>
      <Suspense fallback={<LoadingState />}>
        <PlatformAdmin />
      </Suspense>
    </RequirePlatformOwner>
  );
}
