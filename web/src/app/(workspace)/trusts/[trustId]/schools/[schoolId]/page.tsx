import type { Metadata } from "next";

import { SchoolProfile } from "@/components/trusts/school-profile";

export const metadata: Metadata = { title: "School Profile" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return <SchoolProfile />;
}
