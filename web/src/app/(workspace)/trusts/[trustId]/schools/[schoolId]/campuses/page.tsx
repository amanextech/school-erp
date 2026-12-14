import type { Metadata } from "next";

import { SchoolCampuses } from "@/components/trusts/school-campuses";

export const metadata: Metadata = { title: "Campuses" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return <SchoolCampuses />;
}
