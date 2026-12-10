import { PublicShell } from "@/components/public-shell";

/** No session gate: these pages are for people who are not signed in yet. */
export default function Layout({ children }: LayoutProps<"/">) {
  return <PublicShell>{children}</PublicShell>;
}
