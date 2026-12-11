import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { SupportAccess } from "@/components/platform/pages/governance";

export const metadata: Metadata = { title: "Support Access · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 10 — Support Access. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <SupportAccess />
    </PlatformArea>
  );
}
