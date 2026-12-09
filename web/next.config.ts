import type { NextConfig } from "next";

// Where the FastAPI server runs, e.g. http://127.0.0.1:8000. The browser then calls
// the API on this site's own origin, so the session cookie stays first-party.
const apiOrigin = process.env.SCHOOL_ERP_API_ORIGIN;

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  async rewrites() {
    return apiOrigin
      ? [{ source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` }]
      : [];
  },
  // Invitation links carry a secret in the address.
  async headers() {
    return [
      { source: "/invitations/:path*", headers: [{ key: "Referrer-Policy", value: "no-referrer" }] },
    ];
  },
  logging: { incomingRequests: { ignore: [/\/invitations\//] } },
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
