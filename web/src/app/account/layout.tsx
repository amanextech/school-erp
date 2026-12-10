import { AppShell, SessionGate } from "@/components/app-shell";
import { AccountShell } from "@/components/account/account-shell";

export default function Layout({ children }: LayoutProps<"/account">) {
  return (
    <AppShell>
      <SessionGate>
        <AccountShell>{children}</AccountShell>
      </SessionGate>
    </AppShell>
  );
}
