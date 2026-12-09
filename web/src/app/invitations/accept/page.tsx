import type { Metadata } from "next";

import { AcceptInvitation } from "@/components/invitations/accept";

// The link carries a secret: never pass this address on as a referrer.
export const metadata: Metadata = { title: "Invitation · School ERP", referrer: "no-referrer" };

export default function Page() {
  return <AcceptInvitation />;
}
