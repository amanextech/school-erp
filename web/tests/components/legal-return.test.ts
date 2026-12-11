import { describe, expect, it } from "vitest";

import { legalOrigin, legalReturn } from "@/lib/legal-return";

/** GROUP-B-LEGAL-AND-UX-001: the return destination of the public legal pages. */
const operator = { is_platform_operator: true, platform_activation_pending: false };
const institutional = { is_platform_operator: false, platform_activation_pending: false };

describe("legal page return navigation", () => {
  it("sends a signed-in platform operator straight back to Platform Administration", () => {
    expect(legalReturn(operator, null)).toEqual({
      href: "/platform",
      label: "Back to Platform Administration",
      origin: "platform",
    });
  });

  it("lets the account decide over whatever the link claimed", () => {
    expect(legalReturn(institutional, "platform").href).toBe("/dashboard");
    expect(legalReturn(operator, "app").href).toBe("/platform");
  });

  it("returns a signed-out reader to the entry point they came from, or to /", () => {
    expect(legalReturn(null, "platform").href).toBe("/platform");
    expect(legalReturn(null, null)).toEqual({ href: "/", label: "Back to sign in", origin: null });
  });

  it("accepts only the known origins, so no address can be injected", () => {
    for (const value of ["https://evil.example", "//evil.example", "/platform", "PLATFORM", "", null]) {
      expect(legalOrigin(value)).toBeNull();
      expect(legalReturn(null, legalOrigin(value)).href).toBe("/");
    }
    expect(legalOrigin("platform")).toBe("platform");
  });
});
