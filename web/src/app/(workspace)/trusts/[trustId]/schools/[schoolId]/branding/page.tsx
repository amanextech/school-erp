import type { Metadata } from "next";

import { SchoolBranding } from "@/components/school-compliance/school-branding";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "School branding" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["branding.view"]} schoolScoped>
      <SchoolBranding />
    </RequirePermission>
  );
}
