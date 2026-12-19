import type { Metadata } from "next";

import { Affiliations } from "@/components/school-compliance/affiliations";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Affiliations and recognition" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["school_regulatory.view"]} schoolScoped>
      <Affiliations />
    </RequirePermission>
  );
}
