import type { Metadata } from "next";

import { Sessions } from "@/components/account/sessions";

export const metadata: Metadata = { title: "Sessions · School ERP" };

// The session gate renders this page only for a signed-in user.
export const instant = false;

export default function Page() {
  return <Sessions />;
}
