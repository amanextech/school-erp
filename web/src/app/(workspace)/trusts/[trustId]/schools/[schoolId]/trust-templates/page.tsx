import type { Metadata } from "next";

import { RequirePermission } from "@/components/trusts/require";
import { SchoolTrustTemplates } from "@/components/trusts/school-trust-templates";

export const metadata: Metadata = { title: "Trust templates" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["academic.view"]} schoolScoped>
      <SchoolTrustTemplates />
    </RequirePermission>
  );
}
