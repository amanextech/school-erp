import { AppShell, SessionGate } from "@/components/app-shell";

export default function Layout({ children }: LayoutProps<"/trusts">) {
  return (
    <AppShell>
      <SessionGate>{children}</SessionGate>
    </AppShell>
  );
}
