import type { Metadata } from "next";

import { Approvals } from "@/components/trusts/approvals";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Approvals" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={[]} schoolScoped>
      <Approvals />
    </RequirePermission>
  );
}
