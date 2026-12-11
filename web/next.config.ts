import type { NextConfig } from "next";

import { httpsOnlyFromEnv, securityHeaders } from "./security-headers.mjs";

// Where the FastAPI server runs, e.g. http://127.0.0.1:8000. The browser then calls
// the API on this site's own origin, so the session cookie stays first-party.
const apiOrigin = process.env.SCHOOL_ERP_API_ORIGIN;

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  // Hides the idle Next.js development badge (dev only). Build errors, runtime errors and
  // other diagnostics still appear while developing; production builds are unaffected.
  devIndicators: false,
  // AUTH-ROUTING-001-R2: the retired /login page. Exactly two sign-in entry points remain,
  // "/" (institutional) and "/platform"; old /login links land on "/" (query kept, e.g. next).
  async redirects() {
    return [{ source: "/login", destination: "/", permanent: false }];
  },
  async rewrites() {
    return apiOrigin
      ? [{ source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` }]
      : [];
  },
  // SEC-APP-001: one security-header policy for every page (see security-headers.mjs).
  // Later entries override earlier ones for the same header, so the global policy is first.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: securityHeaders({
          dev: process.env.NODE_ENV === "development",
          httpsOnly: httpsOnlyFromEnv(),
        }),
      },
      // Invitation links carry a secret in the address.
      { source: "/invitations/:path*", headers: [{ key: "Referrer-Policy", value: "no-referrer" }] },
      // Recovery links carry a one-time secret, and no page of this site is cached publicly.
      { source: "/reset-password", headers: [{ key: "Referrer-Policy", value: "no-referrer" }] },
      {
        source: "/",
        headers: [{ key: "Cache-Control", value: "no-store" }],
      },
      {
        source: "/(register|forgot-password|reset-password|account/:path*|trusts/:path*|invitations/:path*|platform/:path*|dashboard/:path*)",
        headers: [{ key: "Cache-Control", value: "no-store" }],
      },
    ];
  },
  logging: { incomingRequests: { ignore: [/\/invitations\//, /\/reset-password/] } },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
