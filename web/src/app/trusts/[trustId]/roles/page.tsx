import type { Metadata } from "next";

import { RoleList } from "@/components/trusts/roles";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Roles · School ERP" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["role.view"]}>
      <RoleList />
    </RequirePermission>
  );
}
