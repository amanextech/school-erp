/**
 * GROUP-B-LEGAL-AND-UX-001 — in the disposable stack only (infrastructure/e2e-environment.ps1).
 *
 * The synthetic Platform Owner drafts and publishes a legal document through /platform/legal
 * against the real FastAPI authorization, reads it on the public page with the shared
 * VEENAKSHARA frame, returns straight to Platform Administration, and signs out with a
 * confirmation that appears once. Nothing here touches the developer database.
 */
import { expect, test } from "@playwright/test";

import { ID_LABEL, OWNER, linkContact, shot, signIn } from "./support";

const LABEL = "1.0-e2e";
const BODY = "Synthetic Privacy Policy text published by the Platform Owner in a disposable test.";

test.describe.configure({ mode: "serial" });

test("the Platform Owner drafts, reviews and publishes a legal document", async ({ page }) => {
  await signIn(page, OWNER.username, OWNER.password);
  // Signed in (either landing), then verify the login email that platform authority needs.
  await expect(page).toHaveURL(/\/(platform|account\/contacts)$/);
  // The Platform header's control is labelled "Sign Out".
  await expect(page.getByRole("button", { name: /^sign out$/i }).first()).toBeVisible();
  await linkContact(page, "email", OWNER.email);
  await page.goto("/platform/legal");
  await expect(page.getByRole("heading", { level: 1, name: "Legal Documents" })).toBeVisible();
  // No notice that the owner cannot draft or publish.
  await expect(page.getByText(/do not include legal administration/)).toHaveCount(0);

  await page.getByRole("button", { name: "New Draft" }).click();
  await page.getByLabel("Version label").fill(LABEL);
  await page.getByLabel(/^Text/).fill(`## Purpose\n\n${BODY}`);
  await page.getByRole("button", { name: "Save draft" }).click();

  const drafts = page.getByTestId("legal-drafts");
  await expect(drafts).toContainText(LABEL);
  await drafts.getByRole("button", { name: "Review text" }).click();
  await expect(page.getByTestId("legal-draft-review")).toContainText(BODY);
  await shot(page, "group-b-owner-draft-review");

  await drafts.getByRole("button", { name: "Publish", exact: true }).click();
  await page.getByRole("button", { name: "Publish now" }).click();
  await expect(page.getByTestId("legal-selected")).toContainText(LABEL);
  await expect(page.getByText("No draft to review.")).toBeVisible();
  await shot(page, "group-b-owner-published");
});

test("a policy opened from Platform Administration returns straight to it", async ({ page }) => {
  await signIn(page, OWNER.username, OWNER.password);
  await expect(page).toHaveURL(/\/platform$/);
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible();

  const [legalPage] = await Promise.all([
    page.context().waitForEvent("page"),
    page.getByTestId("platform-legal-links").getByRole("link", { name: "Privacy Policy" }).click(),
  ]);
  await expect(legalPage).toHaveURL(/\/legal\/privacy-policy\?from=platform$/);
  await expect(legalPage.getByTestId("legal-shell")).toBeVisible();
  await expect(legalPage.getByTestId("legal-page-layout")).toContainText(BODY);
  await expect(legalPage.getByTestId("legal-page-layout")).toContainText(LABEL);
  // The shared identity, but no Platform navigation on the public page.
  await expect(legalPage.getByTestId("legal-header")).toContainText("वीणाक्षर");
  await expect(legalPage.getByRole("navigation", { name: "Platform shortcuts" })).toHaveCount(0);
  await expect(legalPage.getByTestId("platform-legal-links").getByRole("link")).toHaveCount(7);
  await shot(legalPage, "group-b-legal-from-platform");

  const back = legalPage.getByTestId("page-back");
  await expect(back).toHaveText(/Back to Platform Administration/);
  await back.click();
  await expect(legalPage).toHaveURL(/\/platform$/);
  await expect(legalPage.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible();
  await expect(legalPage.getByText("Institutional Sign In")).toHaveCount(0);
  await legalPage.close();
});

test("the sign-out confirmation appears once and never on a refresh or a fresh visit", async ({ page }) => {
  await signIn(page, OWNER.username, OWNER.password);
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible();
  await page.getByRole("button", { name: /^sign out$/i }).first().click();

  const confirmation = page.getByText("You have signed out.").filter({ visible: true });
  await expect(confirmation).toBeVisible();
  // The one-time marker leaves the address straight away.
  await expect(page).toHaveURL(/\/platform$/);
  await shot(page, "group-b-signed-out-once");
  // The session really ended.
  expect((await page.request.get("/api/v1/auth/me")).status()).toBe(401);

  await page.reload();
  await expect(page.getByLabel(ID_LABEL)).toBeVisible();
  await expect(page.getByText("You have signed out.")).toHaveCount(0);

  await page.goto("/platform");
  await expect(page.getByLabel(ID_LABEL)).toBeVisible();
  await expect(page.getByText("You have signed out.")).toHaveCount(0);
});

test("a public visitor reads the published policy and returns to the institutional entry", async ({ page }) => {
  await page.goto("/legal/privacy-policy");
  await expect(page.getByTestId("legal-page-layout")).toContainText(BODY);
  const back = page.getByTestId("page-back");
  await expect(back).toHaveAttribute("href", "/");
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "Platform shortcuts" })).toHaveCount(0);
  await shot(page, "group-b-legal-public");

  // An unpublished document still shows its unavailable state, and the address list is fixed.
  await page.goto("/legal/cookie-policy?from=https%3A%2F%2Fevil.example");
  await expect(page.getByTestId("legal-page-layout")).toContainText("not currently available");
  await expect(page.getByTestId("page-back")).toHaveAttribute("href", "/");
});
