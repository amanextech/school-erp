import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { OrganizationDetails } from "@/components/platform/pages/registry";

export const metadata: Metadata = { title: "Organization Details · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 3 — Organization Details. The number is read on the client (useParams) inside the gate's Suspense boundary. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <OrganizationDetails />
    </PlatformArea>
  );
}
