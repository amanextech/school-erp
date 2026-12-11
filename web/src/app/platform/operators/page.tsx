import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { PlatformOperators } from "@/components/platform/pages/operators";

export const metadata: Metadata = { title: "Platform Operators · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 8 — Platform Operators. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <PlatformOperators />
    </PlatformArea>
  );
}
