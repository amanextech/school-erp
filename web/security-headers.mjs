/**
 * Browser security headers for every page the Next.js server sends (SEC-APP-001).
 *
 * Kept in one plain module so next.config.ts and the unit tests read the same policy.
 * The API's own (stricter, JSON-only) headers are set by FastAPI: backend/app/security_headers.py.
 *
 * Content Security Policy notes
 * - Turnstile (SEC-BOT-001) needs https://challenges.cloudflare.com in script-src and
 *   frame-src, per Cloudflare's CSP reference. Nothing else third-party is allowed.
 * - script-src keeps 'unsafe-inline' (documented exception, docs/APPLICATION-SECURITY.md):
 *   pages are prerendered with `cacheComponents` / partial prefetching, and Next.js streams
 *   inline bootstrap scripts (`self.__next_f.push(...)`). A per-request nonce would force
 *   every page to render dynamically, which the Next.js CSP guide states is incompatible
 *   with partial prerendering; hashes cannot cover per-request streamed scripts. The
 *   remaining risk is reduced by: no third-party script origins except Turnstile, no
 *   'unsafe-eval' in production, object-src 'none', base-uri 'self', frame-ancestors
 *   'none', form-action 'self' and React's output escaping.
 * - style-src keeps 'unsafe-inline' for React `style` attributes and Next.js inline styles;
 *   style injection cannot run script.
 * - Development adds only 'unsafe-eval' (React's dev-only error reconstruction).
 * - HSTS and upgrade-insecure-requests are sent only when the build is made for an
 *   HTTPS-only deployment (SCHOOL_ERP_HTTPS_ONLY=true), so local HTTP is never pinned.
 */

export const TURNSTILE_ORIGIN = "https://challenges.cloudflare.com";

/** @param {{ dev: boolean, httpsOnly: boolean }} options */
export function contentSecurityPolicy({ dev, httpsOnly }) {
  const directives = [
    ["default-src", "'self'"],
    ["script-src", "'self'", "'unsafe-inline'", ...(dev ? ["'unsafe-eval'"] : []), TURNSTILE_ORIGIN],
    ["style-src", "'self'", "'unsafe-inline'"],
    ["img-src", "'self'", "data:", "blob:"],
    ["font-src", "'self'"],
    ["connect-src", "'self'"],
    ["frame-src", TURNSTILE_ORIGIN],
    ["worker-src", "'self'", "blob:"],
    ["manifest-src", "'self'"],
    ["media-src", "'self'"],
    ["object-src", "'none'"],
    ["base-uri", "'self'"],
    ["form-action", "'self'"],
    ["frame-ancestors", "'none'"],
  ];
  if (httpsOnly) directives.push(["upgrade-insecure-requests"]);
  return directives.map((parts) => parts.join(" ")).join("; ");
}

export const PERMISSIONS_POLICY =
  "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()";

/** @param {{ dev: boolean, httpsOnly: boolean }} options */
export function securityHeaders({ dev, httpsOnly }) {
  const headers = [
    { key: "Content-Security-Policy", value: contentSecurityPolicy({ dev, httpsOnly }) },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Permissions-Policy", value: PERMISSIONS_POLICY },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  ];
  if (httpsOnly) {
    // This host only; includeSubDomains/preload wait for the production domain decision.
    headers.push({ key: "Strict-Transport-Security", value: "max-age=31536000" });
  }
  return headers;
}

/**
 * Build-time switch: only a build made for an HTTPS-only deployment sends HSTS.
 * @param {Record<string, string | undefined>} [env]
 */
export function httpsOnlyFromEnv(env = process.env) {
  return (env.SCHOOL_ERP_HTTPS_ONLY ?? "").trim().toLowerCase() === "true";
}
