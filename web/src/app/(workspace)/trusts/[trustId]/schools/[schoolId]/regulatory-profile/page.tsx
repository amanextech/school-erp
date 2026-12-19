import type { Metadata } from "next";

import { RegulatoryProfile } from "@/components/school-compliance/regulatory-profile";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Regulatory profile" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["school_regulatory.view"]} schoolScoped>
      <RegulatoryProfile />
    </RequirePermission>
  );
}
