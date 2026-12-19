import type { Metadata } from "next";

import { TrustRequirements } from "@/components/school-compliance/requirements";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "School document requirements" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["document_requirement.manage"]}>
      <TrustRequirements />
    </RequirePermission>
  );
}
