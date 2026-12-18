import type { Metadata } from "next";

import { AcademicSetup } from "@/components/academics/academic-setup";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Academic setup" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["academic.view"]} schoolScoped>
      <AcademicSetup />
    </RequirePermission>
  );
}
