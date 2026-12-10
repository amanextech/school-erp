import type { Metadata } from "next";

import { PasswordChange } from "@/components/account/password-change";
import { FreshnessNote } from "@/components/account/reauth";

export const metadata: Metadata = { title: "Password and security · School ERP" };

// The session gate renders this page only for a signed-in user.
export const instant = false;

export default function Page() {
  return (
    <div className="space-y-4">
      <FreshnessNote />
      <PasswordChange />
    </div>
  );
}
