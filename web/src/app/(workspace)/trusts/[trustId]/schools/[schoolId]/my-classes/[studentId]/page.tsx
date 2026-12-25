import type { Metadata } from "next";

import { MyStudentProfile } from "@/components/teaching/teacher";

export const metadata: Metadata = { title: "Student" };

// TrustShell renders this page only after the server authorizes the workspace.
export const instant = false;

export default function Page() {
  return <MyStudentProfile />;
}
