/** SEC-APP-001: the page security-header policy (the build's enforcement is checked in the browser). */
import { describe, expect, it } from "vitest";

import { contentSecurityPolicy, httpsOnlyFromEnv, securityHeaders } from "../../security-headers.mjs";

const directive = (csp: string, name: string) =>
  csp.split("; ").find((d) => d === name || d.startsWith(`${name} `));

describe("Content Security Policy", () => {
  const prod = contentSecurityPolicy({ dev: false, httpsOnly: false });

  it("allows only this site plus Cloudflare Turnstile for scripts and frames", () => {
    expect(directive(prod, "script-src")).toBe(
      "script-src 'self' 'unsafe-inline' https://challenges.cloudflare.com",
    );
    expect(directive(prod, "frame-src")).toBe("frame-src https://challenges.cloudflare.com");
    expect(directive(prod, "connect-src")).toBe("connect-src 'self'");
    expect(prod).not.toContain("*");
    expect(prod).not.toMatch(/\bhttp:/);
  });

  it("never allows eval in production, only in development", () => {
    expect(prod).not.toContain("unsafe-eval");
    expect(contentSecurityPolicy({ dev: true, httpsOnly: false })).toContain("'unsafe-eval'");
  });

  it("blocks framing, plugins and base-tag hijacking", () => {
    expect(directive(prod, "frame-ancestors")).toBe("frame-ancestors 'none'");
    expect(directive(prod, "object-src")).toBe("object-src 'none'");
    expect(directive(prod, "base-uri")).toBe("base-uri 'self'");
    expect(directive(prod, "form-action")).toBe("form-action 'self'");
  });

  it("upgrades requests only for HTTPS-only builds", () => {
    expect(prod).not.toContain("upgrade-insecure-requests");
    expect(contentSecurityPolicy({ dev: false, httpsOnly: true })).toContain("upgrade-insecure-requests");
  });
});

describe("Security headers", () => {
  it("sends the standard protections, and HSTS only for HTTPS-only builds", () => {
    const local = Object.fromEntries(securityHeaders({ dev: false, httpsOnly: false }).map((h) => [h.key, h.value]));
    expect(local["X-Frame-Options"]).toBe("DENY");
    expect(local["X-Content-Type-Options"]).toBe("nosniff");
    expect(local["Referrer-Policy"]).toBe("strict-origin-when-cross-origin");
    expect(local["Permissions-Policy"]).toContain("camera=()");
    expect(local["Strict-Transport-Security"]).toBeUndefined();
    const https = Object.fromEntries(securityHeaders({ dev: false, httpsOnly: true }).map((h) => [h.key, h.value]));
    expect(https["Strict-Transport-Security"]).toBe("max-age=31536000");
  });

  it("turns on HTTPS-only behaviour only when explicitly configured", () => {
    expect(httpsOnlyFromEnv({})).toBe(false);
    expect(httpsOnlyFromEnv({ SCHOOL_ERP_HTTPS_ONLY: "1" })).toBe(false);
    expect(httpsOnlyFromEnv({ SCHOOL_ERP_HTTPS_ONLY: "true" })).toBe(true);
  });
});
