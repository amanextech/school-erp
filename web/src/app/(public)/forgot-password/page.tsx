import type { Metadata } from "next";

import { ForgotPassword } from "@/components/auth/recovery";

export const metadata: Metadata = { title: "Forgot password · School ERP" };

// Rendered per visitor; nothing here is shared between people.
export const instant = false;

export default function Page() {
  return <ForgotPassword />;
}
