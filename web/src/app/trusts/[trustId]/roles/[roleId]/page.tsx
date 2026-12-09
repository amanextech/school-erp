import type { Metadata } from "next";

import { RoleDetail } from "@/components/trusts/roles";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Role · School ERP" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["role.view"]}>
      <RoleDetail />
    </RequirePermission>
  );
}
