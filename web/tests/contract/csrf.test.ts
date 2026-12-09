import { describe, expect, it, vi } from "vitest";

import { rememberSession, sessionState } from "@/lib/api/client";
import { registerOrganization, revokeMember } from "@/lib/api/organizations";

import { mockApi } from "../support/harness";

const paths = (api: ReturnType<typeof mockApi>) => api.calls.map((c) => `${c.method} ${c.path}`);

describe("CSRF", () => {
  it("fetches one token and reuses it, including for concurrent changes", async () => {
    const api = mockApi();
    await Promise.all([revokeMember(9001, 2, 3), revokeMember(9001, 2, 4)]);
    await revokeMember(9001, 2, 5);
    expect(api.calls.filter((c) => c.path === "/auth/csrf")).toHaveLength(1);
    for (const write of api.writes()) {
      expect(write.headers["X-CSRF-Token"]).toBe("csrf-synthetic-1");
    }
  });

  it("renews a rejected token and sends the change once more, keeping its key", async () => {
    const api = mockApi();
    rememberSession(7001);
    await revokeMember(9001, 2, 3);
    api.data.csrf = "csrf-synthetic-2";
    api.calls.length = 0;
    const result = await registerOrganization(
      { legal_name: "a", display_name: "b", timezone: "UTC" },
      "same-key",
    );
    expect(result.ok).toBe(true);
    expect(paths(api)).toEqual([
      "POST /organizations",
      "GET /auth/csrf",
      "GET /auth/session",
      "POST /organizations",
    ]);
    expect(api.writes().map((c) => c.headers["Idempotency-Key"])).toEqual(["same-key", "same-key"]);
    expect(api.data.organizations).toHaveLength(3);
  });

  it("retries only once", async () => {
    const api = mockApi();
    rememberSession(7001);
    const real = globalThis.fetch;
    let posts = 0;
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      if (init.method !== "POST") return real(url, init);
      posts += 1;
      return new Response(JSON.stringify({ code: "CSRF_INVALID" }), { status: 403 });
    });
    const result = await revokeMember(9001, 2, 3);
    expect(posts).toBe(2);
    expect(result).toMatchObject({ ok: false, code: "CSRF_INVALID" });
    expect(api.data.members[1].membership_status).toBe("ACTIVE");
  });

  it("does not replay a change under a different sign-in", async () => {
    const api = mockApi();
    rememberSession(7001);
    await revokeMember(9001, 2, 3);
    api.data.csrf = "csrf-synthetic-2";
    api.data.sessionId = 7002;
    api.calls.length = 0;
    const result = await revokeMember(9001, 2, 4);
    expect(result).toMatchObject({ ok: false, code: "SESSION_CHANGED" });
    expect(api.writes()).toHaveLength(1);
    expect(api.data.members.find((m) => m.membership_id === 4)?.membership_status).not.toBe(
      "REVOKED",
    );
  });

  it("sends nothing when the sign-in changed before the first token was fetched", async () => {
    const api = mockApi();
    rememberSession(7001);
    api.data.sessionId = 7002;
    const result = await revokeMember(9001, 2, 3);
    expect(result).toMatchObject({ ok: false, code: "SESSION_CHANGED" });
    expect(api.writes()).toHaveLength(0);
  });

  it("renews a token that is about to expire before sending", async () => {
    const api = mockApi();
    rememberSession(7001);
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const response = await real(url, init);
      if (!url.endsWith("/auth/csrf")) return response;
      const body = await response.json();
      const expires_at = new Date(Date.now() + 30_000).toISOString();
      return new Response(JSON.stringify({ ...body, expires_at }), { status: 200 });
    });
    await revokeMember(9001, 2, 3);
    await revokeMember(9001, 2, 4);
    expect(api.calls.filter((c) => c.path === "/auth/csrf")).toHaveLength(2);
    expect(api.writes()).toHaveLength(2);
  });

  it("does not retry when the screen no longer belongs to the same sign-in", async () => {
    const api = mockApi();
    rememberSession(7001);
    const real = globalThis.fetch;
    let posts = 0;
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      if (init.method !== "POST") return real(url, init);
      posts += 1;
      rememberSession(7002);
      return new Response(JSON.stringify({ code: "CSRF_INVALID" }), { status: 403 });
    });
    await revokeMember(9001, 2, 3);
    expect(posts).toBe(1);
    expect(api.writes()).toHaveLength(0);
  });

  it.each([
    ["a lost connection", () => Promise.reject(new TypeError("network"))],
    ["a server error", () => Promise.resolve(new Response("{}", { status: 500 }))],
  ])("never repeats a change after %s, which may have succeeded", async (_name, answer) => {
    mockApi();
    rememberSession(7001);
    const real = globalThis.fetch;
    let posts = 0;
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      if (init.method !== "POST") return real(url, init);
      posts += 1;
      return answer();
    });
    const result = await registerOrganization(
      { legal_name: "a", display_name: "b", timezone: "UTC" },
      "one-key",
    );
    expect(result.ok).toBe(false);
    expect(posts).toBe(1);
  });

  it("does not repeat an ordinary refusal", async () => {
    const api = mockApi();
    api.fail("POST /organizations/9001/members/2/revoke", 403);
    await revokeMember(9001, 2, 3);
    expect(api.writes()).toHaveLength(1);
  });

  it("sends no change without a session", async () => {
    const api = mockApi();
    api.data.persona = "signed_out";
    const result = await revokeMember(9001, 2, 3);
    expect(result).toMatchObject({ ok: false, kind: "unauthenticated" });
    expect(api.writes()).toHaveLength(0);
    expect(sessionState.isEnded()).toBe(true);
  });
});
