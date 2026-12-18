import type { Metadata } from "next";

import { GovernanceRegister } from "@/components/trusts/governance-register";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Governance register" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["trust_governance.view"]}>
      <GovernanceRegister />
    </RequirePermission>
  );
}
