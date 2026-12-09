import type { Metadata } from "next";

import { RegisterTrust } from "@/components/trusts/register";
import { RequirePlatformOwner } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Register Trust · School ERP" };

// The session gate renders this page only for a signed-in user.
export const instant = false;

export default function Page() {
  return (
    <RequirePlatformOwner>
      <RegisterTrust />
    </RequirePlatformOwner>
  );
}
