import type { Metadata } from "next";

import { TrustList } from "@/components/trusts/trust-list";

export const metadata: Metadata = { title: "Trusts · School ERP" };

// The session gate renders this page only for a signed-in user.
export const instant = false;

export default function Page() {
  return <TrustList />;
}
