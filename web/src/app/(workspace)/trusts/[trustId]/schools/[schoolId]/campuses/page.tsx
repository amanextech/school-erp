import type { Metadata } from "next";

import { SchoolCampuses } from "@/components/trusts/school-campuses";

export const metadata: Metadata = { title: "Campuses" };

export default function Page() {
  return <SchoolCampuses />;
}
