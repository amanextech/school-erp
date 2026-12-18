import type { Metadata } from "next";

import { RequirePermission } from "@/components/trusts/require";
import { TrustTemplates } from "@/components/trusts/trust-templates";

export const metadata: Metadata = { title: "Master templates" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["trust_template.view"]}>
      <TrustTemplates />
    </RequirePermission>
  );
}
