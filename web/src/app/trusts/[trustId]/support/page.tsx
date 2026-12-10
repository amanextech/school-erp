import type { Metadata } from "next";

import { SupportAccess } from "@/components/trusts/support";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Support access · School ERP" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["support_grant.view"]}>
      <SupportAccess />
    </RequirePermission>
  );
}
