import type { Metadata } from "next";

import { RavenTealPreview } from "@/components/design-preview/raven-teal";

export const metadata: Metadata = {
  title: "Theme preview: Raven Teal",
  robots: { index: false, follow: false },
};

/** A public look at Theme B with made-up records. It reads no session and no API. */
export default function Page() {
  return <RavenTealPreview />;
}
