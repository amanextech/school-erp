/**
 * STU-FE-001 browser acceptance: Student Management (STU-001, 002, 003, 007, 024, 027). Runs only inside
 * infrastructure/e2e-environment.ps1 with seed-students.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn, signInRequired, signOut } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
const dialog = (page: Page) => page.getByRole("dialog");
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

async function openStudents(page: Page) {
  await page.getByRole("link", { name: "Students", exact: true }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/schools\/\d+\/students/);
  await expect(page.getByRole("heading", { name: "Students", exact: true })).toBeVisible();
}

function base(page: Page) {
  const m = /\/trusts\/(\d+)\/schools\/(\d+)\//.exec(page.url())!;
  return { trust: Number(m[1]), school: Number(m[2]), path: `/trusts/${m[1]}/schools/${m[2]}/students` };
}

async function openProfile(page: Page, name: string) {
  await page.getByRole("link", { name, exact: true }).first().click();
  await expect(page).toHaveURL(/\/students\/\d+/);
  await expect(page.getByRole("heading", { name })).toBeVisible();
}

const noOverflow = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);

test.describe("STU-FE-001 student management", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01..07: navigate, search, register, handle a duplicate, open the profile", async ({ page }) => {
    await login(page, "stu.admin");
    await openStudents(page);
    const table = page.getByRole("table", { name: "Students" });
    await expect(table.getByText("Asha Rao")).toBeVisible();
    await expect(table.getByText("Ravi Kumar")).toBeVisible();
    await expect(table.getByText("Beta Pupil")).toHaveCount(0);
    await shot(page, "stu-list");

    // Server-backed search: the address carries the filter, the result narrows.
    await page.getByLabel("Name", { exact: true }).fill("Ravi");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page).toHaveURL(/q=Ravi/);
    await expect(table.getByText("Ravi Kumar")).toBeVisible();
    await expect(table.getByText("Asha Rao")).toHaveCount(0);
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(table.getByText("Asha Rao")).toBeVisible();

    // Registration: validation, then success with the new Student ID shown on the profile.
    await page.getByRole("link", { name: "Register student" }).click();
    await page.getByRole("button", { name: "Register student" }).click();
    await expect(page.getByText("Enter the student’s full name.")).toBeVisible();
    await page.getByLabel("Full name").fill("Meera Joshi");
    await page.getByRole("button", { name: "Register student" }).click();
    await expect(page).toHaveURL(/\/students\/\d+\?created=1/);
    await expect(page.getByText(/Their permanent Student ID is \d+/)).toBeVisible();
    await shot(page, "stu-created");

    // Duplicate: same name and date of birth as Asha Rao. Nothing is saved until a reason is given.
    await page.goto(`${base(page).path}/new`);
    await page.getByLabel("Full name").fill("Asha Rao");
    await page.getByLabel(/Date of birth/).fill("2015-06-01");
    await page.getByRole("button", { name: "Register student" }).click();
    await expect(page.getByText(/Possible duplicates were found/)).toBeVisible();
    await expect(page.getByRole("list", { name: "Possible duplicate students" }).getByText("Asha Rao")).toBeVisible();
    await expect(page.getByLabel("Full name")).toHaveValue("Asha Rao");
    await page.getByRole("button", { name: "Register as a different student" }).click();
    await expect(page.getByText("Explain why this is a different student.")).toBeVisible();
    await page.getByLabel("Why is this a different student?").fill("Twin of the existing student");
    await page.getByRole("button", { name: "Register as a different student" }).click();
    await expect(page).toHaveURL(/\/students\/\d+\?created=1/);
    await shot(page, "stu-duplicate-acknowledged");
  });

  test("AC-08..16: personal details, sensitive details, guardians and emergency contacts", async ({ page }) => {
    await login(page, "stu.admin");
    await openStudents(page);
    await openProfile(page, "Ravi Kumar");
    await expect(page.getByText(/Student ID \d+/).first()).toBeVisible();

    // Personal details: only the changed field is saved.
    await tab(page, "Personal details").click();
    await page.getByRole("button", { name: "Edit details" }).click();
    await dialog(page).getByLabel(/Contact phone/).fill("9822012345");
    await dialog(page).getByLabel("Gender").selectOption("MALE");
    await dialog(page).getByRole("button", { name: "Save details" }).click();
    await expect(page.getByText("Personal details saved.")).toBeVisible();
    await expect(page.getByText("9822012345")).toBeVisible();

    // Sensitive details are only read on request and can be hidden again.
    await page.getByRole("button", { name: "Show sensitive details" }).click();
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await dialog(page).getByLabel("Blood group").selectOption("B+");
    await dialog(page).getByRole("button", { name: "Save" }).click();
    await expect(page.getByText("Sensitive details saved.")).toBeVisible();
    await expect(page.getByText("B+")).toBeVisible();
    await page.getByRole("button", { name: "Hide" }).click();
    await expect(page.getByText("B+")).toHaveCount(0);

    // Guardians: add a new person, verify, primary, end.
    await tab(page, "Guardians").click();
    await page.getByRole("button", { name: "Add guardian" }).click();
    await dialog(page).getByLabel("Person", { exact: true }).selectOption("new");
    await dialog(page).getByRole("button", { name: "Add guardian" }).click();
    await expect(dialog(page).getByText("Enter the person’s full name.")).toBeVisible();
    await dialog(page).getByLabel("Full name").fill("Sunita Kumar");
    await dialog(page).getByLabel("Mobile number").fill("+919822000111");
    await dialog(page).getByLabel("Relationship").selectOption("MOTHER");
    await dialog(page).getByLabel("Primary guardian").check();
    await dialog(page).getByRole("button", { name: "Add guardian" }).click();
    await expect(page.getByText("Guardian added.")).toBeVisible();
    const guardians = page.getByRole("table", { name: "Current guardians" });
    await expect(guardians.getByText("Sunita Kumar")).toBeVisible();
    await expect(guardians.getByText("Primary", { exact: true })).toBeVisible();
    await expect(guardians.getByText("Not verified")).toBeVisible();
    await guardians.getByRole("button", { name: "Verify" }).click();
    await dialog(page).getByRole("button", { name: "Record" }).click();
    await expect(page.getByText("Verification recorded.")).toBeVisible();
    await expect(guardians.getByText("Verified", { exact: true })).toBeVisible();

    // A second relationship for the same person is linked from the existing record (no duplicate person).
    await page.getByRole("button", { name: "Add guardian" }).click();
    await dialog(page).getByLabel("Find a person by name").fill("Sunita");
    await dialog(page).getByRole("button", { name: "Search", exact: true }).click();
    await dialog(page).getByLabel("Matching people").selectOption({ label: "Sunita Kumar" });
    await dialog(page).getByLabel("Relationship").selectOption("LEGAL_GUARDIAN");
    await dialog(page).getByRole("button", { name: "Add guardian" }).click();
    await expect(page.getByText("Guardian added.")).toBeVisible();
    // A student has one primary guardian: designating another replaces the first.
    const legal = guardians.getByRole("row", { name: /Legal guardian/ });
    await legal.getByRole("button", { name: "Make primary" }).click();
    await dialog(page).getByRole("button", { name: "Make primary" }).click();
    await expect(page.getByText("Primary guardian set.")).toBeVisible();
    await expect(guardians.getByText("Primary", { exact: true })).toHaveCount(1);
    await expect(legal.getByText("Primary", { exact: true })).toBeVisible();
    await legal.getByRole("button", { name: "Clear primary" }).click();
    await dialog(page).getByRole("button", { name: "Clear primary" }).click();
    await expect(page.getByText("Primary designation cleared.")).toBeVisible();
    await expect(legal.getByRole("button", { name: "Make primary" })).toBeVisible();
    await legal.getByRole("button", { name: "End" }).click();
    await dialog(page).getByRole("button", { name: "End relationship" }).click();
    await expect(page.getByText("Relationship ended.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Past relationships" })).toBeVisible();

    // Emergency contacts: add, priority conflict, amend, end.
    await tab(page, "Emergency contacts").click();
    await page.getByRole("button", { name: "Add contact" }).click();
    await dialog(page).getByRole("button", { name: "Add contact" }).click();
    await expect(dialog(page).getByText(/Search for a person/)).toBeVisible();
    await dialog(page).getByLabel("Find a person by name").fill("Sunita");
    await dialog(page).getByRole("button", { name: "Search", exact: true }).click();
    await dialog(page).getByLabel("Matching people").selectOption({ label: "Sunita Kumar" });
    await dialog(page).getByLabel("Relationship to the student").fill("Mother");
    await dialog(page).getByLabel("Priority").fill("1");
    await dialog(page).getByLabel("May collect the student from school").check();
    await dialog(page).getByRole("button", { name: "Add contact" }).click();
    await expect(page.getByText("Emergency contact added.")).toBeVisible();
    const contacts = page.getByRole("table", { name: "Current emergency contacts" });
    await expect(contacts.getByText("Authorized pickup")).toBeVisible();

    await page.getByRole("button", { name: "Add contact" }).click();
    await dialog(page).getByLabel("Person", { exact: true }).selectOption("new");
    await dialog(page).getByLabel("Full name").fill("Dinesh Kumar");
    await dialog(page).getByLabel("Relationship to the student").fill("Uncle");
    await dialog(page).getByLabel("Priority").fill("1"); // already used
    await dialog(page).getByRole("button", { name: "Add contact" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await expect(dialog(page).getByLabel("Priority")).toHaveValue("1"); // input kept
    await dialog(page).getByLabel("Priority").fill("2");
    await dialog(page).getByRole("button", { name: "Add contact" }).click();
    await expect(page.getByText("Emergency contact added.")).toBeVisible();
    await contacts.getByRole("row", { name: /Uncle/ }).getByRole("button", { name: "Edit" }).click();
    await dialog(page).getByLabel("Relationship to the student").fill("Paternal uncle");
    await dialog(page).getByRole("button", { name: "Save" }).click();
    await expect(page.getByText("Emergency contact updated.")).toBeVisible();
    await contacts.getByRole("row", { name: /Paternal uncle/ }).getByRole("button", { name: "End" }).click();
    await dialog(page).getByRole("button", { name: "End contact" }).click();
    await expect(page.getByText("Emergency contact ended.")).toBeVisible();
    await shot(page, "stu-contacts");

    // The overview summarises them.
    await tab(page, "Overview").click();
    await expect(page.getByText("Current guardians")).toBeVisible();
  });

  test("AC-17..25: documents, identity correction and duplicate review", async ({ page }, info) => {
    await login(page, "stu.admin");
    await openStudents(page);
    await openProfile(page, "Asha Rao");

    await tab(page, "Documents").click();
    await page.getByRole("button", { name: "Upload document" }).click();
    await dialog(page).getByRole("button", { name: "Upload" }).click();
    await expect(dialog(page).getByText("Enter a title.")).toBeVisible();
    await dialog(page).getByLabel("Title").fill("Birth certificate");
    await dialog(page).getByLabel("File").setInputFiles({ name: "birth.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\nsynthetic\n") });
    await dialog(page).getByRole("button", { name: "Upload" }).click();
    await expect(page.getByText("Document uploaded.")).toBeVisible();
    await page.getByRole("button", { name: "Details" }).click();
    await expect(page.getByRole("table", { name: "Document versions" }).getByText("birth.pdf")).toBeVisible();

    // A refused file type is reported by the server and nothing is stored.
    await page.getByRole("button", { name: "Upload new version" }).click();
    await dialog(page).getByLabel("Reason").fill("Wrong type");
    await dialog(page).getByLabel("File").setInputFiles({ name: "x.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a pdf at all") });
    await dialog(page).getByRole("button", { name: "Upload version" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    await page.getByRole("button", { name: "Upload new version" }).click();
    await dialog(page).getByLabel("Reason").fill("Clearer scan");
    await dialog(page).getByLabel("File").setInputFiles({ name: "birth-v2.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\nsecond\n") });
    await dialog(page).getByRole("button", { name: "Upload version" }).click();
    await expect(page.getByText("New version uploaded.")).toBeVisible();
    const versions = page.getByRole("table", { name: "Document versions" });
    await expect(versions.getByText("birth-v2.pdf")).toBeVisible();
    await expect(versions.getByText("birth.pdf")).toBeVisible(); // history kept

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download version 1" }).click();
    expect((await download).suggestedFilename()).toContain("birth");

    await page.getByRole("button", { name: "Record verification" }).click();
    await dialog(page).getByLabel("Verification level").selectOption("INTERNALLY_REVIEWED");
    await dialog(page).getByRole("button", { name: "Record" }).click();
    await expect(page.getByText("Verification recorded.")).toBeVisible();
    await expect(page.getByText("Reviewed internally").first()).toBeVisible();

    await page.getByRole("button", { name: "Retire" }).click();
    await dialog(page).getByRole("button", { name: "Retire document" }).click();
    await expect(page.getByText("Document retired.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Student documents" }).getByText("Retired")).toBeVisible();

    // Identity correction keeps the Student ID and adds a version.
    await tab(page, "Identity and corrections").click();
    await page.getByRole("button", { name: "Correct identity" }).click();
    await dialog(page).getByRole("button", { name: "Record correction" }).click();
    await expect(dialog(page).getByText("A reason is required for every correction.")).toBeVisible();
    await dialog(page).getByLabel("Preferred name").fill("Ashu");
    await dialog(page).getByLabel("Reason for the correction").fill("Family uses a nickname");
    await dialog(page).getByRole("button", { name: "Record correction" }).click();
    await expect(page.getByText(/Identity corrected/)).toBeVisible();
    const history = page.getByRole("table", { name: "Identity versions" });
    await expect(history.getByRole("row")).toHaveCount(3); // header + 2 versions
    await expect(history.getByText("Family uses a nickname")).toBeVisible();
    await shot(page, "stu-identity");

    // The duplicate check opens a case; the decision needs a reason and merges nothing.
    await page.goto(base(page).path);
    await page.getByLabel("Name", { exact: true }).fill("Kiran");
    await page.getByRole("button", { name: "Search" }).click();
    await openProfile(page, "Kiran Shah");
    await tab(page, "Identity and corrections").click();
    await page.getByRole("button", { name: "Check for duplicates" }).click();
    await expect(page.getByText(/possible duplicate case/)).toBeVisible();
    await page.getByRole("link", { name: "Review duplicate cases" }).click();
    await expect(page.getByRole("heading", { name: "Duplicate review" })).toBeVisible();
    await page.getByRole("button", { name: "Record decision" }).first().click();
    await dialog(page).getByRole("button", { name: "Record decision" }).click();
    await expect(dialog(page).getByText("A reason is required for every decision.")).toBeVisible();
    await dialog(page).getByLabel("Decision").selectOption("NOT_DUPLICATE");
    await dialog(page).getByLabel("Reason").fill("Different dates of birth on the certificates");
    await dialog(page).getByRole("button", { name: "Record decision" }).click();
    await expect(page.getByText(/No student was merged or changed/)).toBeVisible();
    // Both students still exist.
    await page.goto(base(page).path);
    await expect(page.getByRole("table", { name: "Students" }).getByText("Asha Rao").first()).toBeVisible();
    info.annotations.push({ type: "note", description: "duplicate decision recorded; students unchanged" });
  });

  test("AC-09/13/19/28: read-only roles and separate permissions", async ({ page }) => {
    await login(page, "stu.viewer");
    await openStudents(page);
    await expect(page.getByRole("link", { name: "Register student" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Duplicate review" })).toHaveCount(0);
    await expect(page.getByLabel("Admission number")).toHaveCount(0);
    await openProfile(page, "Asha Rao");
    await expect(tab(page, "Guardians")).toHaveCount(0);
    await expect(tab(page, "Documents")).toHaveCount(0);
    await tab(page, "Personal details").click();
    await expect(page.getByRole("button", { name: "Edit details" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Show sensitive details" })).toHaveCount(0);
    await tab(page, "Identity and corrections").click();
    await expect(page.getByRole("button", { name: "Correct identity" })).toHaveCount(0);
    // Typing the protected addresses gives no tool and no data.
    await page.goto(`${base(page).path}/new`);
    await expect(page.getByText("Not available to your account")).toBeVisible();
    await page.goto(`${base(page).path}/duplicates`);
    await expect(page.getByText("Not available to your account")).toBeVisible();
    // The server refuses too: frontend hiding is not the boundary.
    const b = base(page);
    const refused = await apiFromPage(page, "GET", `/api/v1/organizations/${b.trust}/schools/${b.school}/student-duplicate-cases`);
    expect([403, 404]).toContain(refused.status);
    await signOut(page);

    await login(page, "stu.partial");
    await openStudents(page);
    await openProfile(page, "Asha Rao");
    await tab(page, "Guardians").click();
    await expect(page.getByText(/masked for your role/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Add guardian" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Verify" })).toHaveCount(0);
    await tab(page, "Documents").click();
    await expect(page.getByRole("button", { name: "Upload document" })).toHaveCount(0);
    await shot(page, "stu-partial");
  });

  test("AC-26/27/29/31: school and trust isolation, workspace switching, expired session", async ({ page, context }) => {
    // Alpha's student ids are read by the administrator, then tried by Beta's administrator.
    await login(page, "stu.admin");
    await openStudents(page);
    const alpha = base(page);
    await openProfile(page, "Asha Rao");
    const alphaStudent = /\/students\/(\d+)/.exec(page.url())![1];
    await signOut(page);

    await login(page, "stu.beta");
    await openStudents(page);
    await expect(page.getByRole("table", { name: "Students" }).getByText("Beta Pupil")).toBeVisible();
    await expect(page.getByText("Asha Rao")).toHaveCount(0);
    await page.goto(`/trusts/${alpha.trust}/schools/${alpha.school}/students/${alphaStudent}`);
    await expect(page.getByText("Asha Rao")).toHaveCount(0);
    const direct = await apiFromPage(page, "GET", `/api/v1/organizations/${alpha.trust}/schools/${alpha.school}/students/${alphaStudent}`);
    expect([403, 404]).toContain(direct.status);
    await signOut(page);

    await login(page, "stu.other");
    const other = await apiFromPage(page, "GET", `/api/v1/organizations/${alpha.trust}/schools/${alpha.school}/students/${alphaStudent}`);
    expect([403, 404]).toContain(other.status);
    await signOut(page);

    // One person with two School workspaces: nothing from Alpha stays after switching to Beta.
    await login(page, "stu.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Work in Student School Alpha/ }).click();
    await openStudents(page);
    await expect(page.getByRole("table", { name: "Students" }).getByText("Asha Rao").first()).toBeVisible();
    const switcher = page.getByTestId("workspace-switcher");
    await switcher.selectOption({ label: "Student School Beta — Student Trust One" });
    await expect(page.getByTestId("workspace-identity").locator("option:checked")).toContainText("Student School Beta");
    await page.getByRole("link", { name: "Students", exact: true }).first().click();
    await expect(page.getByRole("table", { name: "Students" }).getByText("Beta Pupil")).toBeVisible();
    await expect(page.getByText("Asha Rao")).toHaveCount(0);
    await expect(page.getByText("Ravi Kumar")).toHaveCount(0);
    // Beta's role here is view-only.
    await expect(page.getByRole("link", { name: "Register student" })).toHaveCount(0);

    // An expired session ends in the sign-in page, not in a stale student list.
    await context.clearCookies();
    await page.reload();
    await signInRequired(page);
    await expect(page.getByText("Beta Pupil")).toHaveCount(0);
  });

  test("AC-34..37: tablet and mobile layouts, keyboard and labelled controls", async ({ page }) => {
    await login(page, "stu.admin");
    await openStudents(page);
    for (const [name, size] of [["tablet", { width: 768, height: 1024 }], ["mobile", { width: 390, height: 844 }]] as const) {
      await page.setViewportSize(size);
      await expect(page.getByRole("heading", { name: "Students", exact: true })).toBeVisible();
      await expect(page.getByRole("link", { name: "Asha Rao" }).first()).toBeVisible();
      await noOverflow(page);
      await shot(page, `stu-list-${name}`);
      await page.getByRole("link", { name: "Asha Rao" }).first().click();
      await expect(page.getByRole("heading", { name: "Asha Rao" })).toBeVisible();
      await noOverflow(page);
      for (const section of ["Guardians", "Emergency contacts", "Documents"]) {
        await tab(page, section).click();
        await noOverflow(page);
      }
      await shot(page, `stu-profile-${name}`);
      await tab(page, "Emergency contacts").click();
      await page.getByRole("button", { name: "Add contact" }).click();
      await expect(dialog(page)).toBeVisible();
      await noOverflow(page);
      await shot(page, `stu-dialog-${name}`);
      await page.keyboard.press("Escape");
      await expect(dialog(page)).toHaveCount(0);
      await page.goBack();
    }
    // Keyboard: tabs move with the arrow keys; every dialog control has a label.
    await page.setViewportSize({ width: 1280, height: 860 });
    await page.getByRole("link", { name: "Asha Rao" }).first().click();
    await tab(page, "Overview").focus();
    await page.keyboard.press("ArrowRight");
    await expect(tab(page, "Personal details")).toHaveAttribute("aria-selected", "true");
    await tab(page, "Identity and corrections").click();
    await page.getByRole("button", { name: "Correct identity" }).click();
    const unlabeled = await dialog(page).locator("input, select, textarea").evaluateAll((els) =>
      els.filter((el) => !(el as HTMLInputElement).labels?.length && !el.getAttribute("aria-label")).length,
    );
    expect(unlabeled).toBe(0);
  });
});
