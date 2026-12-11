import { PlatformShell } from "@/components/platform/shell";

/**
 * PLATFORM-ADMIN-UI-013: the one shared Platform Administration frame. It always renders
 * its page segment: the sign-in / access gates live in the pages (PlatformEntry for
 * /platform, PlatformArea for every other page), so instant-navigation validation can see
 * the whole route.
 */
export default function Layout({ children }: LayoutProps<"/platform">) {
  return <PlatformShell>{children}</PlatformShell>;
}
