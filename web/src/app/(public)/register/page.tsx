import type { Metadata } from "next";

import { Register } from "@/components/auth/register";

export const metadata: Metadata = { title: "Create an account · School ERP" };

// Rendered per visitor; nothing here is shared between people.
export const instant = false;

export default function Page() {
  return <Register />;
}
