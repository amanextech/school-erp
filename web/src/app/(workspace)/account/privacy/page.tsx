import type { Metadata } from "next";

import { AccountPrivacy } from "@/components/account/privacy";

export const metadata: Metadata = { title: "Privacy and data rights" };

export default function Page() {
  return <AccountPrivacy />;
}
