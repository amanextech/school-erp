import type { Metadata } from "next";

import { Committees } from "@/components/school-compliance/committees";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Committees and membership" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["committee.view"]} schoolScoped>
      <Committees />
    </RequirePermission>
  );
}
