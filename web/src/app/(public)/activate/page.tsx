import type { Metadata } from "next";

import { Activate } from "@/components/auth/activate";

// The link carries a one-time secret: never pass this address on as a referrer.
export const metadata: Metadata = { title: "Activate account", referrer: "no-referrer" };

// Rendered per visitor; nothing here is shared between people.
export const instant = false;

export default function Page() {
  return <Activate />;
}
