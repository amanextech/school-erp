/**
 * TRUST-FE-016 browser acceptance: Trustees & Governing Body Register.
 * Runs only inside infrastructure/e2e-environment.ps1 with seed-governance.py. All people,
 * bodies and references are synthetic; screenshots show only synthetic records.
 */
import { expect, test, type Page } from "@playwright/test";

import { expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustOne = 0;
const day = (offset: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
async function openRegister(page: Page) {
  await page.getByRole("link", { name: "Governance Register" }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/governance-register$/);
  trustOne = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await expect(page.getByRole("tablist", { name: "Governance register sections" })).toBeVisible();
}
const dialog = (page: Page) => page.getByRole("dialog");
const tab = (page: Page, name: string) => page.getByRole("tab", { name });
const panel = (page: Page) => page.getByRole("tabpanel");

async function addBody(page: Page, code: string, name: string) {
  await page.getByRole("button", { name: "Add governing body" }).first().click();
  await dialog(page).getByLabel("Code").fill(code);
  await dialog(page).getByLabel("Name").fill(name);
  await dialog(page).getByLabel("Type").selectOption("BOARD_OF_TRUSTEES");
  await dialog(page).getByRole("button", { name: "Create body" }).click();
  await expect(dialog(page)).toHaveCount(0);
}
async function addMember(page: Page, name: string, link?: boolean) {
  await page.getByRole("button", { name: "Add member" }).click();
  await dialog(page).getByLabel("Full name").fill(name);
  if (link) await dialog(page).getByLabel(/Link to an existing application user/).selectOption({ index: 1 });
  await dialog(page).getByRole("button", { name: "Record member" }).click();
  await expect(dialog(page)).toHaveCount(0);
}

test.describe("TRUST-FE-016 governance register", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01/02/03: empty state, create and edit governing bodies", async ({ page }) => {
    await login(page, "gov.admin");
    await openRegister(page);
    await expect(page.getByText("No governing bodies yet")).toBeVisible();
    await addBody(page, "BOT", "Board of Trustees");
    await addBody(page, "ADV", "Advisory Panel");
    await expect(page.getByRole("heading", { name: "Board of Trustees" })).toBeVisible();
    await page.getByRole("button", { name: "Edit" }).first().click();
    await dialog(page).getByLabel("Description").fill("Governs the institution");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Governing body updated.")).toBeVisible();
    await expect(page.getByText("Governs the institution")).toBeVisible();
  });

  test("AC-04/12: members, optionally linked, with no application access created", async ({ page }) => {
    await login(page, "gov.admin");
    await openRegister(page);
    await tab(page, "Governance Members").click();
    await expect(panel(page).getByText(/does not create a sign-in account/)).toBeVisible();
    await addMember(page, "Asha Trustee");
    await addMember(page, "Ravi Representative", true);
    await expect(page.getByText("Member recorded. No application access was created.")).toBeVisible();
    const ravi = page.getByRole("row", { name: /Ravi Representative/ });
    await expect(ravi.getByText("Linked")).toBeVisible();
    await expect(ravi.getByText(/no access granted/i)).toBeVisible();
    await expect(page.getByRole("row", { name: /Asha Trustee/ }).getByText("None")).toBeVisible();
    await shot(page, "gov-members");
  });

  test("AC-05/06/07: appoint, refuse overlap and bad dates", async ({ page }) => {
    await login(page, "gov.admin");
    await openRegister(page);
    await tab(page, "Offices & Appointments").click();
    await expect(page.getByText("No appointments yet")).toBeVisible();
    const appoint = async (from: string, to = "") => {
      await page.getByRole("button", { name: "Appoint", exact: true }).click();
      await dialog(page).getByLabel("Governing body").selectOption({ label: "Board of Trustees" });
      await dialog(page).getByLabel("Member").selectOption({ label: "Asha Trustee" });
      await dialog(page).getByLabel("Office or designation").fill("Trustee");
      await dialog(page).getByLabel("Tenure starts").fill(from);
      if (to) await dialog(page).getByLabel(/Tenure ends/).fill(to);
    };
    await appoint("2024-01-01");
    await dialog(page).getByRole("button", { name: "Record appointment" }).click();
    await expect(page.getByText("Appointment recorded.")).toBeVisible();
    await expect(page.getByRole("row", { name: /Asha Trustee/ })).toBeVisible();

    // Overlap: refused by the server, message shown, form stays open.
    await appoint("2025-06-01");
    await dialog(page).getByRole("button", { name: "Record appointment" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    // Inconsistent tenure: caught before sending.
    await appoint("2025-06-01", "2025-01-01");
    await dialog(page).getByRole("button", { name: "Record appointment" }).click();
    await expect(dialog(page).getByText("The end date cannot be before the start date.")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await shot(page, "gov-appointments");
  });

  test("AC-10/11: designate a representative through the appointment model", async ({ page }) => {
    await login(page, "gov.admin");
    await openRegister(page);
    await tab(page, "Authorized Representatives").click();
    await expect(panel(page).getByText(/not a digital signing authority/)).toBeVisible();
    await page.getByRole("button", { name: "Designate representative" }).click();
    await dialog(page).getByLabel("Governing body").selectOption({ label: "Board of Trustees" });
    await dialog(page).getByLabel("Member").selectOption({ label: "Ravi Representative" });
    await dialog(page).getByLabel("Tenure starts").fill("2024-01-01");
    await dialog(page).getByRole("button", { name: "Record appointment" }).click();
    await expect(dialog(page).getByText("State what the representative may act for.")).toBeVisible();
    await dialog(page).getByLabel("What the representative may act for").fill("Bank liaison");
    await dialog(page).getByRole("button", { name: "Record appointment" }).click();
    await expect(page.getByText("Representative designated.")).toBeVisible();
    await expect(panel(page).getByText("Purpose: Bank liaison")).toBeVisible();
    await expect(panel(page).getByRole("row", { name: /Asha Trustee/ })).toHaveCount(0);

    // The same record appears in Offices & appointments; there is no separate representative record.
    await tab(page, "Offices & Appointments").click();
    await expect(panel(page).getByRole("row", { name: /Ravi Representative/ }).getByText("Authorized representative")).toBeVisible();
    await shot(page, "gov-representatives");
  });

  test("AC-08/09: end a tenure, reappoint as a new record, cancel a future one", async ({ page }) => {
    await login(page, "gov.admin");
    await openRegister(page);
    await tab(page, "Offices & Appointments").click();
    const asha = () => panel(page).getByRole("row", { name: /Asha Trustee/ });
    await asha().getByRole("button", { name: "End tenure" }).click();
    await dialog(page).getByRole("button", { name: "End tenure" }).click();
    await expect(dialog(page).getByText("Say why the tenure is ending.")).toBeVisible();
    await dialog(page).getByLabel("Reason").fill("Moved away");
    // The last day is inclusive, so ending on yesterday makes the tenure past today.
    await dialog(page).getByLabel("Last day of tenure").fill(day(-1));
    await dialog(page).getByRole("button", { name: "End tenure" }).click();
    await expect(page.getByText("Tenure ended. The record is kept.")).toBeVisible();
    await expect(asha().getByText("Past")).toBeVisible();
    await expect(asha().getByRole("button", { name: /delete/i })).toHaveCount(0);

    await asha().getByRole("button", { name: "Reappoint" }).click();
    await dialog(page).getByLabel("Tenure starts").fill(day(30));
    await dialog(page).getByRole("button", { name: "Record reappointment" }).click();
    await expect(page.getByText("Reappointed. The earlier record is kept.")).toBeVisible();
    await expect(panel(page).getByRole("row", { name: /Asha Trustee/ })).toHaveCount(2);

    await panel(page).getByRole("row", { name: /Asha Trustee.*Future/ }).getByRole("button", { name: "Cancel" }).click();
    await dialog(page).getByLabel("Reason").fill("Not proceeding");
    await dialog(page).getByRole("button", { name: "Cancel appointment" }).click();
    await expect(page.getByText("Appointment cancelled. The record is kept.")).toBeVisible();
    await expect(panel(page).getByRole("row", { name: /Asha Trustee/ })).toHaveCount(2);
  });

  test("AC-14: retiring a body with a current appointment is refused; an empty one retires", async ({ page }) => {
    await login(page, "gov.admin");
    await openRegister(page);
    const card = (name: string) =>
      page.getByRole("heading", { name }).locator("xpath=ancestor::div[.//button[normalize-space()='Retire']][1]");
    await card("Board of Trustees").getByRole("button", { name: "Retire" }).click();
    await expect(dialog(page).getByText(/Nothing is ended automatically/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Retire governing body" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await expect(card("Board of Trustees").getByText("Active", { exact: true })).toBeVisible();

    await card("Advisory Panel").getByRole("button", { name: "Retire" }).click();
    await dialog(page).getByRole("button", { name: "Retire governing body" }).click();
    await expect(page.getByText(/Governing body retired/)).toBeVisible();
    await expect(page.getByText("Retired", { exact: true })).toBeVisible();
  });

  test("AC-13: historical and as-of views", async ({ page }) => {
    await login(page, "gov.admin");
    await openRegister(page);
    await tab(page, "Governance History").click();
    await page.getByLabel("As of").fill("2020-01-01");
    await expect(panel(page).getByText("No appointments in force on this date.").first()).toBeVisible();
    await page.getByLabel("As of").fill(day(0));
    await expect(panel(page).getByText("Ravi Representative").first()).toBeVisible();
    // Past and cancelled records are listed, read-only.
    await expect(panel(page).getByRole("row", { name: /Asha Trustee/ })).toBeVisible();
    await expect(panel(page).getByRole("button", { name: /edit|end tenure|reappoint|retire|appoint/i })).toHaveCount(0);
    await panel(page).getByLabel("Tenure").selectOption("CANCELLED");
    await expect(panel(page).getByRole("row", { name: /Asha Trustee/ })).toBeVisible();
    await shot(page, "gov-history");
  });

  test("AC-15: view-only user sees the register without management actions", async ({ page }) => {
    await login(page, "gov.viewer");
    await openRegister(page);
    await expect(page.getByText(/Changing it needs the governance management permission/)).toBeVisible();
    await expect(page.getByRole("heading", { name: "Board of Trustees" })).toBeVisible();
    await expect(page.getByRole("button", { name: /add|edit|retire|appoint|designate|end tenure/i })).toHaveCount(0);
    await tab(page, "Governance Members").click();
    await expect(panel(page).getByRole("row", { name: /Asha Trustee/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /add member|edit/i })).toHaveCount(0);
  });

  test("AC-16: School-only user and another Trust's administrator see nothing", async ({ page, browser }) => {
    await login(page, "gov.school");
    await expect(page.getByRole("link", { name: "Governance Register" })).toHaveCount(0);
    await page.goto(`/trusts/${trustOne}/governance-register`);
    await expect(page.getByRole("tablist", { name: "Governance register sections" })).toHaveCount(0);
    await expect(page.getByText("Board of Trustees")).toHaveCount(0);

    const other = await (await browser.newContext()).newPage();
    await login(other, "gov.other");
    await other.goto(`/trusts/${trustOne}/governance-register`);
    await expect(other.getByRole("tablist", { name: "Governance register sections" })).toHaveCount(0);
    for (const text of ["Board of Trustees", "Asha Trustee", "Ravi Representative"]) {
      await expect(other.getByText(text)).toHaveCount(0);
    }
    await other.context().close();
  });

  test("AC-17: switching workspace leaves no governance data behind", async ({ page }) => {
    await login(page, "gov.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Trust-wide/ }).click();
    await openRegister(page);
    await expect(page.getByRole("heading", { name: "Board of Trustees" })).toBeVisible();
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Gov School Alpha — Gov Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByText("Board of Trustees")).toHaveCount(0);
    await expect(page.getByText("Ravi Representative")).toHaveCount(0);
    await expect(page.getByRole("tablist", { name: "Governance register sections" })).toHaveCount(0);
  });

  test("AC-18: mobile, tablet and keyboard", async ({ page }) => {
    await login(page, "gov.admin");
    for (const [w, h, label] of [[390, 844, "mobile"], [768, 1024, "tablet"]] as const) {
      await page.setViewportSize({ width: w, height: h });
      await page.goto(`/trusts/${trustOne}/governance-register`);
      await expect(page.getByRole("tablist", { name: "Governance register sections" })).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(1);
      await shot(page, `gov-${label}`);
    }
    await page.setViewportSize({ width: 1280, height: 860 });
    await tab(page, "Governing Bodies").focus();
    await page.keyboard.press("ArrowRight");
    await expect(tab(page, "Governance Members")).toHaveAttribute("aria-selected", "true");
    await expect(tab(page, "Governance Members")).toBeFocused();
  });
});
