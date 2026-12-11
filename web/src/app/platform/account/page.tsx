import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { PlatformAccount } from "@/components/platform/pages/account";

export const metadata: Metadata = { title: "My Account · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 13 — My Account. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <PlatformAccount />
    </PlatformArea>
  );
}
