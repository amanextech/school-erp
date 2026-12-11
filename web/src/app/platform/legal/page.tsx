import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { LegalDocuments } from "@/components/platform/pages/legal";

export const metadata: Metadata = { title: "Legal Documents · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 9 — Legal Documents. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <LegalDocuments />
    </PlatformArea>
  );
}
