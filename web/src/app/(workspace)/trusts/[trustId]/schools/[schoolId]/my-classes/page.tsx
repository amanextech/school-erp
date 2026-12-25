import type { Metadata } from "next";

import { MyTeaching } from "@/components/teaching/teacher";

export const metadata: Metadata = { title: "My teaching" };

// TrustShell renders this page only after the server authorizes the workspace.
export const instant = false;

export default function Page() {
  return <MyTeaching />;
}
