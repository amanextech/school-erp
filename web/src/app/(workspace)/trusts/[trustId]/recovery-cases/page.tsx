import type { Metadata } from "next";

import { RecoveryCases } from "@/components/trusts/recovery-cases";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Account recovery" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["account_recovery.manage"]} anySchool>
      <RecoveryCases />
    </RequirePermission>
  );
}
