import type { Metadata } from "next";

import { ResetPassword } from "@/components/auth/recovery";

// The link carries a one-time secret: never pass this address on as a referrer.
export const metadata: Metadata = { title: "Reset password · School ERP", referrer: "no-referrer" };

// Rendered per visitor; nothing here is shared between people.
export const instant = false;

export default function Page() {
  return <ResetPassword />;
}
