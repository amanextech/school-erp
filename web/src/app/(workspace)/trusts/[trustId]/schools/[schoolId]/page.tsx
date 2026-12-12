import type { Metadata } from "next";

import { SchoolProfile } from "@/components/trusts/school-profile";

export const metadata: Metadata = { title: "School Profile" };

export default function Page() {
  return <SchoolProfile />;
}
