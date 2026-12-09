import type { Metadata } from "next";

import { TrustProfile } from "@/components/trusts/profile";

export const metadata: Metadata = { title: "Trust profile · School ERP" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return <TrustProfile />;
}
