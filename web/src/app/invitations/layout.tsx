import { AppShell } from "@/components/app-shell";

/** No session gate: an invitation can be read before signing in. */
export default function Layout({ children }: LayoutProps<"/invitations">) {
  return <AppShell>{children}</AppShell>;
}
