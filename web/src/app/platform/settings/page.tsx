import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { PlatformConfiguration } from "@/components/platform/pages/governance";

export const metadata: Metadata = { title: "Configuration · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 12 — Platform Configuration. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <PlatformConfiguration />
    </PlatformArea>
  );
}
