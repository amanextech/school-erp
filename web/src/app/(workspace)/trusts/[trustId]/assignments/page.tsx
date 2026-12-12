import type { Metadata } from "next";

import { Assignments } from "@/components/trusts/assignments";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Role assignments" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["role.view"]} schoolScoped>
      <Assignments />
    </RequirePermission>
  );
}
