import type { Metadata } from "next";

import { ApprovalDetail } from "@/components/trusts/approval-detail";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Approval request" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={[]} schoolScoped>
      <ApprovalDetail />
    </RequirePermission>
  );
}
