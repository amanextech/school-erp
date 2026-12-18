import type { Metadata } from "next";

import { TrustCampuses } from "@/components/trusts/trust-campuses";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Campuses" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["campus.view"]}>
      <TrustCampuses />
    </RequirePermission>
  );
}
