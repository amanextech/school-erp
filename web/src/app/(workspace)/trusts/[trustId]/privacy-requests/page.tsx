import type { Metadata } from "next";

import { OrganizationPrivacyRequests } from "@/components/trusts/privacy-requests";

export const metadata: Metadata = { title: "Privacy requests" };

export default function Page() {
  return <OrganizationPrivacyRequests />;
}
