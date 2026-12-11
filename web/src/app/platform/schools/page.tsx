import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { SchoolsDirectory } from "@/components/platform/pages/registry";

export const metadata: Metadata = { title: "Schools · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 5 — Schools. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <SchoolsDirectory />
    </PlatformArea>
  );
}
