import type { Metadata } from "next";

import { TeachingAdmin } from "@/components/teaching/admin";

export const metadata: Metadata = { title: "Teaching and record access" };

// TrustShell renders this page only after the server authorizes the workspace.
export const instant = false;

export default function Page() {
  return <TeachingAdmin />;
}
