import { vi } from "vitest";

/** Stand-in for next/navigation, set per test. */
export const navigation = {
  params: {} as Record<string, string>,
  pathname: "/trusts/9001",
  search: new URLSearchParams(),
  push: vi.fn(),
  replace: vi.fn(),
};

export const nextNavigationMock = {
  useParams: () => navigation.params,
  usePathname: () => navigation.pathname,
  useSearchParams: () => navigation.search,
  useRouter: () => ({ push: navigation.push, replace: navigation.replace }),
};
