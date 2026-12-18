import type { Metadata } from "next";

import { RequirePermission } from "@/components/trusts/require";
import { TrustBranding } from "@/components/trusts/trust-branding";

export const metadata: Metadata = { title: "Institutional branding" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["trust_branding.view"]}>
      <TrustBranding />
    </RequirePermission>
  );
}
