import type { Metadata } from "next";

import { DelegationCenter } from "@/components/delegations/delegation-center";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Delegation" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["role.view"]} schoolScoped anySchool>
      <DelegationCenter />
    </RequirePermission>
  );
}
