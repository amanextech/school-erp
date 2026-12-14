import { expect, test, type Page } from "@playwright/test";

import { OWNER, shot, signIn } from "./support";

const LEGAL_ROUTES = [
  ["Privacy Policy", "/legal/privacy-policy"],
  ["Terms of Service", "/legal/terms-of-service"],
  ["Cookie Policy", "/legal/cookie-policy"],
  ["Data Collection Notice", "/legal/data-collection-notice"],
  ["Data Rights & Grievance", "/legal/data-rights-and-grievance"],
  ["Security & Privacy", "/legal/security-and-privacy"],
  ["Acceptable Use Policy", "/legal/acceptable-use-policy"],
] as const;

async function noHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

test("refined public footer links navigate to all seven legal pages on desktop and mobile", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto("/");

  const footer = page.getByTestId("legal-footer");
  await expect(footer).toBeVisible();
  await expect(footer).toHaveAttribute("data-variant", "public");
  await expect(footer.getByRole("link")).toHaveCount(7);
  await expect(footer).toContainText("AMANEX Tech Services LLP. All rights reserved.");
  await expect(footer).not.toContainText("Unavailable");
  await noHorizontalOverflow(page);
  await shot(page, "fe02-desktop-home-footer");

  for (const [label, href] of LEGAL_ROUTES) {
    const link = footer.getByRole("link", { name: label });
    await expect(link).toHaveAttribute("href", href);
    await page.goto(href);
    await expect(page.getByTestId("legal-page-layout")).toBeVisible();
    await expect(page.getByText("This document is not currently available.")).toBeVisible();
    await noHorizontalOverflow(page);
  }

  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  await expect(page.getByTestId("legal-footer")).toBeVisible();
  await noHorizontalOverflow(page);
  await shot(page, "fe02-mobile-login-footer");
});

test("authenticated shell renders compact non-fixed legal footer", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await signIn(page, OWNER.username, OWNER.password);
  await expect(page.getByRole("button", { name: /^Sign out$/i }).first()).toBeVisible();

  await page.goto("/account");
  const footer = page.getByTestId("legal-footer").filter({ visible: true });
  await expect(footer).toBeVisible();
  await expect(footer).toHaveAttribute("data-variant", "authenticated");
  const position = await footer.evaluate((el) => getComputedStyle(el).position);
  expect(position).not.toBe("fixed");
  await noHorizontalOverflow(page);
});
