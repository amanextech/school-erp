import type { Metadata } from "next";

import { OnboardSchool } from "@/components/trusts/onboard-school";
import { RequirePlatformOwner } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Onboard a school · School ERP" };

// The session gate renders this page only for a signed-in user.
export const instant = false;

export default function Page() {
  return (
    <RequirePlatformOwner>
      <OnboardSchool />
    </RequirePlatformOwner>
  );
}
