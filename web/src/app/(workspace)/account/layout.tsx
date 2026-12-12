import { AccountShell } from "@/components/account/account-shell";
import type { ReactNode } from "react";

export default function Layout({ children }: { children: ReactNode }) {
  return <AccountShell>{children}</AccountShell>;
}
