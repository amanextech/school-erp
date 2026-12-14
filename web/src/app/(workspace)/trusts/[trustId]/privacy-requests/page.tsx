import type { Metadata } from "next";

import { OrganizationPrivacyRequests } from "@/components/trusts/privacy-requests";

export const metadata: Metadata = { title: "Privacy requests" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return <OrganizationPrivacyRequests />;
}
