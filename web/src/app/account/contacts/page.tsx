import type { Metadata } from "next";

import { Contacts } from "@/components/account/contacts";

export const metadata: Metadata = { title: "Email and mobile · School ERP" };

// The session gate renders this page only for a signed-in user.
export const instant = false;

export default function Page() {
  return <Contacts />;
}
