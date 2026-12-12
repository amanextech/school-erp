import type { Metadata } from "next";

import { Staff } from "@/components/trusts/staff";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Staff" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["membership.view"]} schoolScoped>
      <Staff />
    </RequirePermission>
  );
}
