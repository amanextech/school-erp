import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { OrganizationsDirectory } from "@/components/platform/pages/registry";

export const metadata: Metadata = { title: "Organizations · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 2 — Organizations & Trusts. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <OrganizationsDirectory />
    </PlatformArea>
  );
}
