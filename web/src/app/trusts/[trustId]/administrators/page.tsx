import type { Metadata } from "next";

import { SuperAdmins } from "@/components/trusts/super-admins";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Super Admins · School ERP" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["role.view", "membership.view"]}>
      <SuperAdmins />
    </RequirePermission>
  );
}
