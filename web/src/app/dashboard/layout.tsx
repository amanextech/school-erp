import { AppShell } from "@/components/app-shell";

/**
 * Always renders its page segment: the session gate lives in the page, so
 * instant-navigation validation can see the whole route.
 */
export default function Layout({ children }: LayoutProps<"/dashboard">) {
  return <AppShell>{children}</AppShell>;
}
