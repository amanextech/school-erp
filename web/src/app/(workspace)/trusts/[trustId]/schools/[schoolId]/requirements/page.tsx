import type { Metadata } from "next";

import { SchoolRequirements } from "@/components/school-compliance/requirements";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Required documents" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["document.view"]} schoolScoped>
      <SchoolRequirements />
    </RequirePermission>
  );
}
