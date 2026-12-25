import type { Metadata } from "next";

import { AccessHistory } from "@/components/access/access-history";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Access history" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["audit.view"]} schoolScoped anySchool>
      <AccessHistory />
    </RequirePermission>
  );
}
