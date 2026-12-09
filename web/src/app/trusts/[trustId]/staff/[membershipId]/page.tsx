import type { Metadata } from "next";

import { MemberDetail } from "@/components/trusts/member-detail";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Staff member · School ERP" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["membership.view"]}>
      <MemberDetail />
    </RequirePermission>
  );
}
