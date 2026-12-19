import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const spawnMock = vi.fn<(...args: unknown[]) => { unref: () => void }>(() => ({
  unref: vi.fn(),
}));
const existsSyncMock = vi.fn<(...args: unknown[]) => boolean>(() => true);
const mkdirSyncMock = vi.fn();

vi.mock("node:child_process", () => ({
  spawn: (...args: unknown[]) => spawnMock(...args),
}));

vi.mock("node:fs", async (importOriginal) => {
  const actual = await importOriginal<typeof import("node:fs")>();
  return {
    ...actual,
    existsSync: (...args: unknown[]) => existsSyncMock(...args),
    mkdirSync: (...args: unknown[]) => mkdirSyncMock(...args),
  };
});

import { POST } from "@/app/api/dev/launch-session/route";

function makeReq(
  body: unknown,
  opts: {
    host?: string;
    origin?: string | null;
    secFetchSite?: string | null;
    cookie?: string | null;
    contentType?: string;
  } = {},
) {
  const headers = new Headers();
  headers.set("host", opts.host ?? "127.0.0.1:3000");
  if (opts.origin !== null) headers.set("origin", opts.origin ?? "http://127.0.0.1:3000");
  if (opts.secFetchSite !== null) headers.set("sec-fetch-site", opts.secFetchSite ?? "same-origin");
  if (opts.cookie !== null) headers.set("cookie", opts.cookie ?? "erp_session=abc");
  headers.set("content-type", opts.contentType ?? "application/json");
  return new NextRequest("http://127.0.0.1:3000/api/dev/launch-session", {
    method: "POST",
    headers,
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

describe("POST /api/dev/launch-session (DEV-SESSION-001)", () => {
  const origEnv = { ...process.env };

  beforeEach(() => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("SCHOOL_ERP_ENV", "development");
    vi.stubEnv("SCHOOL_ERP_DEV_SESSION_LAUNCHER", "1");
    vi.stubEnv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local");
    spawnMock.mockClear();
    existsSyncMock.mockReturnValue(true);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            is_platform_operator: true,
            platform_activation_pending: false,
            platform_roles: ["PLATFORM_OWNER"],
          }),
          { status: 200 },
        ),
      ),
    );
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    process.env = { ...origEnv };
  });

  it("returns 404 in production mode", async () => {
    vi.stubEnv("NODE_ENV", "production");
    const res = await POST(makeReq({ profile: "trustee" }));
    expect(res.status).toBe(404);
    expect(spawnMock).not.toHaveBeenCalled();
  });

  it("returns 404 when explicit SCHOOL_ERP_DEV_SESSION_LAUNCHER flag is missing", async () => {
    vi.stubEnv("SCHOOL_ERP_DEV_SESSION_LAUNCHER", "0");
    const res = await POST(makeReq({ profile: "trustee" }));
    expect(res.status).toBe(404);
    expect(spawnMock).not.toHaveBeenCalled();
  });

  it("rejects non-loopback host and cross-origin requests with 403", async () => {
    const rHost = await POST(makeReq({ profile: "trustee" }, { host: "evil.example:3000" }));
    expect(rHost.status).toBe(403);

    const rOrigin = await POST(makeReq({ profile: "trustee" }, { origin: "https://evil.example" }));
    expect(rOrigin.status).toBe(403);

    const rSite = await POST(makeReq({ profile: "trustee" }, { secFetchSite: "cross-site" }));
    expect(rSite.status).toBe(403);
    expect(spawnMock).not.toHaveBeenCalled();
  });

  it("rejects unauthenticated and non-owner callers", async () => {
    const rNoCookie = await POST(makeReq({ profile: "trustee" }, { cookie: null }));
    expect(rNoCookie.status).toBe(401);

    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            is_platform_operator: true,
            platform_activation_pending: false,
            platform_roles: ["PLATFORM_SUPPORT"],
          }),
          { status: 200 },
        ),
      ),
    );
    const rSupport = await POST(makeReq({ profile: "trustee" }));
    expect(rSupport.status).toBe(403);
    expect(spawnMock).not.toHaveBeenCalled();
  });

  it("rejects invalid profile values", async () => {
    const res = await POST(makeReq({ profile: "admin" }));
    expect(res.status).toBe(400);
    expect(spawnMock).not.toHaveBeenCalled();
  });

  it("spawns Edge with shell:false and fixed profile dir for active PLATFORM_OWNER, and enforces cooldown", async () => {
    const res = await POST(makeReq({ profile: "principal" }));
    expect(res.status).toBe(200);
    expect(spawnMock).toHaveBeenCalledTimes(1);
    const [exe, args, opts] = spawnMock.mock.calls[0] as unknown as [string, string[], { shell: boolean }];
    expect(exe.toLowerCase()).toContain("msedge.exe");
    expect(args).toEqual([
      // The separator is the host's: "\\" on Windows, "/" on the Linux runner.
      expect.stringMatching(/^--user-data-dir=.*browser-profiles[\\/]principal$/),
      "--no-first-run",
      "http://127.0.0.1:3000/",
    ]);
    expect(opts.shell).toBe(false);

    // Immediate repeat triggers 429 cooldown
    const res2 = await POST(makeReq({ profile: "principal" }));
    expect(res2.status).toBe(429);
  });

  it("fails closed without launching when Microsoft Edge is unavailable or backend auth cannot be verified", async () => {
    existsSyncMock.mockReturnValue(false);
    const rNoEdge = await POST(makeReq({ profile: "trustee" }));
    expect(rNoEdge.status).toBe(503);
    expect(spawnMock).not.toHaveBeenCalled();

    existsSyncMock.mockReturnValue(true);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("ECONNREFUSED");
      }),
    );
    const rNoAuth = await POST(makeReq({ profile: "trustee" }));
    expect(rNoAuth.status).toBe(503);
    expect(spawnMock).not.toHaveBeenCalled();
  });
});
