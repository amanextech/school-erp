import { spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { NextResponse, type NextRequest } from "next/server";

const ALLOWED_PROFILES = new Set(["trustee", "principal"] as const);
type AllowedProfile = "trustee" | "principal";

const TARGET_URL = "http://127.0.0.1:3000/";
const COOLDOWN_MS = 3000;
const lastLaunchByProfile = new Map<AllowedProfile, number>();

const ALLOWED_ORIGINS = new Set(["http://127.0.0.1:3000", "http://localhost:3000"]);
const LOOPBACK_HOSTS = new Set(["127.0.0.1:3000", "localhost:3000", "[::1]:3000"]);

function resolveEdgeExecutable(): string | null {
  const candidates = [
    path.join(process.env["ProgramFiles(x86)"] ?? "C:\\Program Files (x86)", "Microsoft", "Edge", "Application", "msedge.exe"),
    path.join(process.env.ProgramFiles ?? "C:\\Program Files", "Microsoft", "Edge", "Application", "msedge.exe"),
  ];
  return candidates.find((candidate) => existsSync(candidate)) ?? null;
}

function isEnabled(): boolean {
  return (
    process.env.NODE_ENV === "development" &&
    process.env.SCHOOL_ERP_ENV !== "production" &&
    process.env.SCHOOL_ERP_DEV_SESSION_LAUNCHER === "1"
  );
}

/**
 * Local development-only launcher for isolated institutional Edge profiles.
 * Guarded by explicit enablement, loopback host/origin/same-origin checks,
 * active PLATFORM_OWNER session verification, strict profile allowlist,
 * cooldown rate-limiting, and shell-free direct executable spawning.
 */
export async function POST(req: NextRequest) {
  if (!isEnabled()) {
    return NextResponse.json(
      { code: "NOT_AVAILABLE", message: "Development session launcher is not enabled." },
      { status: 404 },
    );
  }

  const host = req.headers.get("host")?.toLowerCase() ?? "";
  if (!LOOPBACK_HOSTS.has(host)) {
    return NextResponse.json(
      { code: "FORBIDDEN", message: "Launcher is restricted to loopback access." },
      { status: 403 },
    );
  }

  const origin = req.headers.get("origin");
  const secFetchSite = req.headers.get("sec-fetch-site");
  if (!origin || !ALLOWED_ORIGINS.has(origin) || (secFetchSite && secFetchSite !== "same-origin")) {
    return NextResponse.json(
      { code: "FORBIDDEN", message: "Cross-origin requests are not allowed." },
      { status: 403 },
    );
  }

  const contentType = req.headers.get("content-type") ?? "";
  if (!contentType.toLowerCase().includes("application/json")) {
    return NextResponse.json(
      { code: "INVALID_INPUT", message: "Expected application/json request." },
      { status: 400 },
    );
  }

  const cookieHeader = req.headers.get("cookie") ?? "";
  if (!cookieHeader) {
    return NextResponse.json(
      { code: "UNAUTHENTICATED", message: "Authentication is required." },
      { status: 401 },
    );
  }

  const apiOrigin = (process.env.SCHOOL_ERP_API_ORIGIN ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
  let meRes: Response;
  try {
    meRes = await fetch(`${apiOrigin}/api/v1/auth/me`, {
      method: "GET",
      headers: { Accept: "application/json", Cookie: cookieHeader },
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      { code: "UNAVAILABLE", message: "Could not verify session with the backend." },
      { status: 503 },
    );
  }

  if (meRes.status === 401) {
    return NextResponse.json(
      { code: "UNAUTHENTICATED", message: "Authentication is required." },
      { status: 401 },
    );
  }
  if (!meRes.ok) {
    return NextResponse.json(
      { code: "FORBIDDEN", message: "Session verification failed." },
      { status: 403 },
    );
  }

  const me = (await meRes.json()) as {
    is_platform_operator?: boolean;
    platform_activation_pending?: boolean;
    platform_roles?: string[];
  };
  if (
    !me.is_platform_operator ||
    me.platform_activation_pending ||
    !Array.isArray(me.platform_roles) ||
    !me.platform_roles.includes("PLATFORM_OWNER")
  ) {
    return NextResponse.json(
      { code: "FORBIDDEN", message: "Only an active Platform Owner may use the dev session launcher." },
      { status: 403 },
    );
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json(
      { code: "INVALID_INPUT", message: "Invalid JSON body." },
      { status: 400 },
    );
  }

  const profile =
    typeof body === "object" && body !== null && "profile" in body
      ? (body as { profile?: unknown }).profile
      : undefined;

  if (typeof profile !== "string" || !ALLOWED_PROFILES.has(profile as AllowedProfile)) {
    return NextResponse.json(
      { code: "INVALID_INPUT", message: "Profile must be 'trustee' or 'principal'." },
      { status: 400 },
    );
  }

  const validProfile = profile as AllowedProfile;
  const now = Date.now();
  const prev = lastLaunchByProfile.get(validProfile) ?? 0;
  if (now - prev < COOLDOWN_MS) {
    return NextResponse.json(
      { code: "RATE_LIMITED", message: "Please wait a moment before launching this profile again." },
      { status: 429 },
    );
  }

  const edgeExe = resolveEdgeExecutable();
  if (!edgeExe) {
    return NextResponse.json(
      { code: "EDGE_UNAVAILABLE", message: "Microsoft Edge executable was not found on this machine." },
      { status: 503 },
    );
  }

  const localAppData = process.env.LOCALAPPDATA;
  if (!localAppData) {
    return NextResponse.json(
      { code: "UNAVAILABLE", message: "LOCALAPPDATA is not configured." },
      { status: 503 },
    );
  }

  const profileDir = path.join(localAppData, "SchoolERP", "browser-profiles", validProfile);
  mkdirSync(profileDir, { recursive: true });

  lastLaunchByProfile.set(validProfile, now);

  try {
    const child = spawn(
      edgeExe,
      [`--user-data-dir=${profileDir}`, "--no-first-run", TARGET_URL],
      { detached: true, stdio: "ignore", shell: false },
    );
    child.unref();
  } catch {
    return NextResponse.json(
      { code: "LAUNCH_FAILED", message: "Could not start Microsoft Edge." },
      { status: 500 },
    );
  }

  return NextResponse.json({ ok: true, profile: validProfile, url: TARGET_URL }, { status: 200 });
}
