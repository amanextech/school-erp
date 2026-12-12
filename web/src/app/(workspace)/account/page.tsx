import type { Metadata } from "next";

import { PasswordChange } from "@/components/account/password-change";
import { FreshnessNote } from "@/components/account/reauth";

export const metadata: Metadata = { title: "My Account" };

export default function Page() {
  return (
    <div className="space-y-4">
      <FreshnessNote />
      <PasswordChange />
    </div>
  );
}
