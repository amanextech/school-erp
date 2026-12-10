import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { PlatformAdmin } from "@/components/trusts/platform";
import { RegisterTrust } from "@/components/trusts/register";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

async function fillRegistration() {
  await userEvent.type(screen.getByLabelText("Legal name"), "  Example Education Trust ");
  await userEvent.type(screen.getByLabelText("Display name"), "Example Trust");
}
const submit = () => userEvent.click(screen.getByRole("button", { name: "Register Trust" }));

describe("Trust registration", () => {
  it("validates required fields before calling the server", async () => {
    const api = mockApi();
    render(<RegisterTrust />);
    await submit();
    expect(screen.getByText("Enter the legal name.")).toBeTruthy();
    expect(screen.getByLabelText("Legal name").getAttribute("aria-invalid")).toBe("true");
    expect(api.calls).toHaveLength(0);
  });

  it("registers once with an idempotency key and offers the first appointment", async () => {
    const api = mockApi();
    render(<RegisterTrust />);
    await fillRegistration();
    await userEvent.dblClick(screen.getByRole("button", { name: "Register Trust" }));
    expect(await screen.findByRole("heading", { name: "Trust registered" })).toBeTruthy();
    expect(api.writes()).toHaveLength(1);
    expect(api.writes()[0].body).toEqual({
      legal_name: "Example Education Trust",
      display_name: "Example Trust",
      timezone: "Asia/Kolkata",
    });
    expect(api.writes()[0].headers["Idempotency-Key"]).toBeTruthy();

    await userEvent.type(
      screen.getByLabelText("First Super Administrator’s email"),
      "trustee@example.test",
    );
    await userEvent.click(screen.getByRole("button", { name: "Appoint Super Administrator" }));
    expect(await screen.findByText(/invitation to be the first Super Administrator was recorded/)).toBeTruthy();
    expect(api.writes()[1].path).toBe("/organizations/9003/super-admins/first");
  });

  it("reuses the key on retry and changes it when the details change", async () => {
    const api = mockApi();
    api.offline("POST /organizations");
    render(<RegisterTrust />);
    await fillRegistration();
    await submit();
    expect(await screen.findByRole("alert")).toBeTruthy();
    await submit();
    await userEvent.type(screen.getByLabelText("Display name"), " 2");
    await submit();
    const keys = api.writes().map((call) => call.headers["Idempotency-Key"]);
    expect(keys[0]).toBe(keys[1]);
    expect(keys[2]).not.toBe(keys[1]);
  });

  it("explains refusal and server validation", async () => {
    const api = mockApi();
    api.fail("POST /organizations", 403);
    render(<RegisterTrust />);
    await fillRegistration();
    await submit();
    expect(await screen.findByText("Only a platform owner can register a Trust.")).toBeTruthy();
    api.fail("POST /organizations", 422, "timezone is not a known IANA time zone.");
    await submit();
    expect(await screen.findByText("Time zone is not a known IANA time zone.")).toBeTruthy();
  });
});

describe("Trust activation and deactivation", () => {
  const start = () => {
    navigation.search = new URLSearchParams("trust=9001&version=1");
    render(<PlatformAdmin />);
  };
  const review = () => userEvent.click(screen.getByRole("button", { name: "Deactivate Trust…" }));
  const confirm = () =>
    userEvent.click(
      within(screen.getByRole("dialog", { name: "Deactivate Trust 9001?" })).getByRole("button", {
        name: "Deactivate Trust",
      }),
    );

  it("requires a reason", async () => {
    const api = mockApi();
    start();
    await review();
    expect(screen.getByText("Give a reason. It is kept in the audit history.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.calls).toHaveLength(0);
  });

  it("confirms, sends version and reason, then offers reactivation", async () => {
    const api = mockApi();
    start();
    await userEvent.type(screen.getByLabelText("Reason"), "Contract ended");
    await review();
    expect(api.calls).toHaveLength(0);
    await confirm();
    expect(await screen.findByText(/is now inactive/)).toBeTruthy();
    expect(api.writes()[0]).toMatchObject({
      path: "/organizations/9001/deactivate",
      body: { expected_row_version: 1, reason: "Contract ended" },
    });
    expect(screen.getByLabelText("Record version")).toHaveProperty("value", "2");

    await userEvent.type(screen.getByLabelText("Reason"), "Renewed");
    await userEvent.click(screen.getByRole("button", { name: "Reactivate Trust…" }));
    await userEvent.click(screen.getByRole("button", { name: "Reactivate Trust" }));
    expect(await screen.findByText(/is now active/)).toBeTruthy();
    expect(api.writes()[1].path).toBe("/organizations/9001/activate");
  });

  it.each([
    [403, "Refused.", "Only a platform owner can change a Trust’s status."],
    [409, "Organization is already inactive.", "Organization is already inactive."],
  ])("keeps the dialog open on a %i", async (status, message, shown) => {
    const api = mockApi();
    api.fail("POST /organizations/9001/deactivate", status, message);
    start();
    await userEvent.type(screen.getByLabelText("Reason"), "Test");
    await review();
    await confirm();
    expect(await within(screen.getByRole("dialog")).findByText(shown)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
