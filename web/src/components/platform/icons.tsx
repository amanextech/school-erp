/**
 * Outline icons from the approved Platform Administration mockups (PLATFORM-ADMIN-UI-013),
 * reproduced path-for-path. Decorative: every use sits beside visible text or an
 * accessible name, so the SVG itself is hidden from assistive technology.
 */
import type { ReactNode } from "react";

const PATHS = {
  overview: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <rect x="14" y="14" width="7" height="7" rx="1" />
    </>
  ),
  organizations: (
    <>
      <rect x="4" y="7" width="16" height="14" rx="1" />
      <path d="M8 7V3h8v4M8 11h2m4 0h2M8 15h2m4 0h2M11 21v-4h2v4" />
    </>
  ),
  schools: <path d="M3 10 12 4l9 6v11H3zM3 10h18M8 21v-7h8v7M10 10h4" />,
  operators: (
    <>
      <circle cx="9" cy="7" r="3" />
      <path d="M3 21v-2a6 6 0 0 1 12 0v2M17 5a3 3 0 0 1 0 6m1 4a5 5 0 0 1 3 5" />
    </>
  ),
  legal: <path d="M6 2h9l4 4v16H6zM15 2v5h4M9 12h7M9 16h7M9 20h4" />,
  support: (
    <>
      <path d="M12 2 4 6v6c0 5 3 8 8 10 5-2 8-5 8-10V6z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  audit: <path d="M7 3h10v18H7zM5 5H3v14h2M10 8h4M10 12h4M10 16h4" />,
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3m0 14v3M2 12h3m14 0h3M4.9 4.9 7 7m10 10 2.1 2.1M19.1 4.9 17 7M7 17l-2.1 2.1" />
    </>
  ),
  account: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 22a8 8 0 0 1 16 0" />
    </>
  ),
  signOut: <path d="M9 4H4v16h5M14 7l5 5-5 5M8 12h11" />,
  collapse: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16m7-11-3 3 3 3" />
    </>
  ),
  expand: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16m4-11 3 3-3 3" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l4 2" />
    </>
  ),
  pulse: <path d="M2 12h5l3-7 4 14 3-7h5" />,
  history: <path d="M3 11a9 9 0 1 1 2 6M3 4v7h7M12 7v5l4 2" />,
  plus: <path d="M12 5v14M5 12h14" />,
  check: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12 3 3 5-6" />
    </>
  ),
  filter: <path d="M4 6h16M7 12h10M10 18h4" />,
  arrow: <path d="M5 12h14m-6-6 6 6-6 6" />,
  warning: <path d="m12 2 10 19H2zM12 9v5m0 3v.5" />,
  checklist: <path d="m3 6 2 2 3-4m3 2h10M3 14l2 2 3-4m3 2h10M11 21h10" />,
  search: (
    <>
      <circle cx="11" cy="11" r="7" />
      <path d="m16 16 5 5" />
    </>
  ),
  pin: (
    <>
      <path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0z" />
      <circle cx="12" cy="10" r="3" />
    </>
  ),
  pencil: <path d="M4 20h5L20 9l-5-5L4 15zM13 6l5 5" />,
  lock: (
    <>
      <rect x="5" y="11" width="14" height="11" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </>
  ),
  refresh: <path d="M20 8a8 8 0 0 0-14-3L4 7m0-4v4h4M4 16a8 8 0 0 0 14 3l2-2m0 4v-4h-4" />,
  mail: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="m4 7 8 6 8-6" />
    </>
  ),
  phone: (
    <>
      <rect x="7" y="2" width="10" height="20" rx="2" />
      <path d="M11 18h2" />
    </>
  ),
  globe: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 0 0 18" />
    </>
  ),
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof PATHS;

export type IconTone =
  | "orange"
  | "purple"
  | "blue"
  | "teal"
  | "green"
  | "brown"
  | "indigo"
  | "cyan"
  | "red";

export function Icon({
  name,
  size = 21,
  tone,
  className = "",
}: {
  name: IconName;
  size?: number;
  tone?: IconTone;
  className?: string;
}) {
  return (
    <svg
      className={`pa-ico ${tone ? `pa-c-${tone}` : ""} ${className}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
