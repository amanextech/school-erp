import type { Metadata } from "next";

import { PasswordChange } from "@/components/account/password-change";
import { ProfileNameCard } from "@/components/account/profile-name";
import { FreshnessNote } from "@/components/account/reauth";

export const metadata: Metadata = { title: "My Account" };

export default function Page() {
  return (
    <div className="space-y-4">
      <FreshnessNote />
      <ProfileNameCard />
      <PasswordChange />
    </div>
  );
}
