/**
 * Test-harness helpers. Captured messages are read from the per-run capture file the
 * API's capture-only adapter writes (outside the application; there is no HTTP route).
 */
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

export const RUN = process.env.E2E_RUN_ID ?? "local";
export const OWNER = {
  username: process.env.E2E_OWNER_USERNAME ?? "",
  password: process.env.E2E_OWNER_PASSWORD ?? "",
  email: process.env.E2E_OWNER_EMAIL ?? "",
};
export const PASSWORD = `Synthetic E2E passphrase ${RUN}`;
export const NEW_PASSWORD = `Changed synthetic passphrase ${RUN}`;
export const ID_LABEL = "Username, email or mobile number";

interface Captured {
  message_id: string;
  channel: "EMAIL" | "SMS";
  kind: "OTP" | "PASSWORD_RECOVERY";
  recipient: string;
  purpose: string;
  secret: string;
  run_id: string;
}

function readOutbox(): Captured[] {
  const file = process.env.E2E_CAPTURE_FILE;
  if (!file || !existsSync(file)) return [];
  return readFileSync(file, "utf-8")
    .split("\n")
    .filter(Boolean)
    .map((line) => JSON.parse(line) as Captured)
    .filter((item) => item.run_id === RUN); // never read another run's messages
}

export const capturedCount = (recipient: string, kind?: Captured["kind"]) =>
  readOutbox().filter((m) => m.recipient === recipient && (!kind || m.kind === kind)).length;

/** The newest captured secret for a recipient that arrived after `after` earlier messages. */
export async function captured(recipient: string, after = 0, kind?: Captured["kind"]): Promise<string> {
  for (let attempt = 0; attempt < 60; attempt++) {
    const items = readOutbox().filter((m) => m.recipient === recipient && (!kind || m.kind === kind));
    if (items.length > after) return items[items.length - 1].secret;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`No captured message for ${recipient}`);
}

/** Unique synthetic contact values for one run. */
let counter = 0;
const STAMP = (Date.now() % 1679616).toString(36); // per process: reruns on a held stack do not collide
export function unique(label: string) {
  counter += 1;
  const n = `${Date.now() % 100000}${counter}`.padStart(6, "0").slice(-6);
  const tag = `${RUN}${STAMP}${counter}`;
  return {
    username: `${label}.${tag}`.slice(0, 32),
    email: `${label}.${tag}@synthetic.example`,
    // Valid Indian mobile range, synthetic.
    mobile: `+9198${RUN.replace(/\D/g, "").padEnd(2, "7").slice(0, 2)}${n}`,
  };
}

export async function shot(page: Page, name: string) {
  const dir = process.env.E2E_REPORT_DIR;
  if (dir) await page.screenshot({ path: path.join(dir, "screenshots", `${name}.png`), fullPage: true });
}

/**
 * AUTH-ROUTING-001-R2: exactly two sign-in entry points share one form. The synthetic
 * platform owner signs in at /platform; every other account at the institutional entry "/".
 */
export function entryFor(identifier: string): "/" | "/platform" {
  return identifier !== "" && (identifier === OWNER.username || identifier === OWNER.email)
    ? "/platform"
    : "/";
}

export async function signIn(page: Page, identifier: string, password: string, next?: string) {
  const entry = entryFor(identifier);
  await page.goto(next ? `${entry}?next=${encodeURIComponent(next)}` : entry);
  // GROUP-A-UI-FIX-001: single-step sign-in — identifier and password on one form.
  await page.getByLabel(ID_LABEL).fill(identifier);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const submit = page.getByRole("button", { name: "Sign in" });
  await expect(submit).toBeEnabled({ timeout: 30_000 });
  await submit.click();
}

/** Signed in: the header offers sign-out (the address is no longer a sign-in signal). */
export async function expectSignedIn(page: Page) {
  await expect(page.getByRole("button", { name: /^Sign out$/i }).first()).toBeVisible();
}

export async function signOut(page: Page) {
  // The header's sign-out control; it returns to the account's own sign-in entry point.
  await page.getByRole("button", { name: /^Sign out$/i }).first().click();
  // Next.js keeps recently visited pages mounted but hidden (display: none) for back/forward
  // navigation; a hidden copy can hold the same text. Only the visible confirmation counts.
  const confirmation = page.getByText("You have signed out.").filter({ visible: true });
  await expect(confirmation).toBeVisible();
  await recordHiddenCopies(page, "You have signed out.");
  await signInRequired(page);
}

/** AUTH-ROUTING-001-R2 diagnostic: where every element with this text sits, visible or not. */
async function recordHiddenCopies(page: Page, text: string) {
  const found = await page.evaluate((wanted) => {
    return [...document.querySelectorAll("div,p,span")]
      .filter((el) => el.childElementCount === 0 && el.textContent?.trim() === wanted)
      .map((el) => {
        let hiddenBy = "";
        for (let node: Element | null = el; node; node = node.parentElement) {
          if (getComputedStyle(node).display === "none") {
            hiddenBy = `${node.tagName.toLowerCase()}[style="${node.getAttribute("style") ?? ""}"]`;
            break;
          }
        }
        return { visible: el.getClientRects().length > 0, hiddenBy };
      });
  }, text);
  test.info().annotations.push({
    type: "hidden-copies",
    description: `${page.url()} :: ${JSON.stringify(found)}`,
  });
}

/**
 * Without a valid session a protected screen shows no records: it sends the visitor to the
 * sign-in form at its entry point ("/" or "/platform"). Hidden retained pages are ignored.
 */
export async function signInRequired(page: Page) {
  await expect(page.getByLabel(ID_LABEL).filter({ visible: true })).toBeVisible();
  await expect(
    page
      .getByRole("heading", { name: /^(Institutional|Platform Administration) Sign In$/ })
      .filter({ visible: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out", exact: true })).toHaveCount(0);
}

/** Fill a 6-digit code step and submit it with the named button. */
export async function enterCode(page: Page, code: string, button: string) {
  await page.getByLabel("6-digit code").fill(code);
  await page.getByRole("button", { name: button, exact: true }).click();
}

/** Add and verify an email or mobile on /account/contacts with the captured code. */
export async function linkContact(page: Page, kind: "email" | "mobile", value: string) {
  await page.goto("/account/contacts");
  const input = page.getByLabel(kind === "email" ? "Email address" : "Mobile number", { exact: true });
  const form = page.locator("form").filter({ has: input });
  await input.fill(value);
  const before = capturedCount(value);
  await form.getByRole("button", { name: "Send a verification code" }).click();
  await enterCode(page, await captured(value, before), "Verify");
  await expect(page.getByLabel("6-digit code")).toHaveCount(0);
}

/** Register through /register with an email or mobile and the captured code. */
export async function registerContact(page: Page, target: string, first = "Kiran", last = "Mehta") {
  await page.goto("/register");
  await page.getByLabel("First name").fill(first);
  await page.getByLabel("Last name").fill(last);
  await page.getByLabel(ID_LABEL).fill(target);
  const before = capturedCount(target);
  const sendBtn = page.getByRole("button", { name: "Send verification code" });
  await expect(sendBtn).toBeEnabled({ timeout: 30_000 });
  await sendBtn.click();
  await enterCode(page, await captured(target, before), "Verify and create account");
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
}

/** Calls the API from inside the signed-in browser page (same cookies), for API-layer checks. */
export async function apiFromPage(
  page: Page,
  method: string,
  url: string,
  body?: unknown,
  csrf: "session" | "none" | "bad" = "session",
  extraHeaders: Record<string, string> = {},
) {
  return page.evaluate(
    async ({ method, url, body, csrf, extraHeaders }) => {
      const headers: Record<string, string> = { "Content-Type": "application/json", ...extraHeaders };
      if (csrf === "session") {
        const r = await fetch("/api/v1/auth/csrf", { credentials: "same-origin" });
        if (r.ok) headers["X-CSRF-Token"] = (await r.json()).csrf_token;
      } else if (csrf === "bad") {
        headers["X-CSRF-Token"] = "forged.token.value.sig";
      }
      const response = await fetch(url, {
        method,
        headers,
        credentials: "same-origin",
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      let json: unknown = null;
      try {
        json = await response.json();
      } catch {}
      return { status: response.status, json: json as Record<string, unknown> | null };
    },
    { method, url, body, csrf, extraHeaders },
  );
}
