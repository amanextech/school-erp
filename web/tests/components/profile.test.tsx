import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { TrustProfile } from "@/components/trusts/profile";

import { mockApi, renderInTrust } from "../support/harness";

const edit = () => userEvent.click(screen.getByRole("button", { name: "Edit details" }));
const save = () => userEvent.click(screen.getByRole("button", { name: "Save changes" }));

describe("Trust profile and contact details", () => {
  it("shows the record and sends only changed fields with the version", async () => {
    const api = mockApi();
    const reload = vi.fn(async () => {});
    renderInTrust(<TrustProfile />, undefined, reload);
    expect(screen.getByText("office@example.test")).toBeTruthy();

    await edit();
    await userEvent.clear(screen.getByLabelText(/Contact email/));
    await userEvent.type(screen.getByLabelText(/Contact phone/), "+91 79 4000 1234");
    await save();
    expect(await screen.findByText("Profile saved.")).toBeTruthy();
    expect(api.writes()[0]).toMatchObject({ method: "PATCH", path: "/organizations/9001" });
    expect(api.writes()[0].body).toEqual({
      expected_row_version: 1,
      contact_email: null,
      contact_phone: "+91 79 4000 1234",
    });
    expect(reload).toHaveBeenCalled();
  });

  it("validates contact details", async () => {
    const api = mockApi();
    renderInTrust(<TrustProfile />);
    await edit();
    await userEvent.type(screen.getByLabelText(/Contact phone/), "abc");
    await userEvent.clear(screen.getByLabelText(/Contact email/));
    await userEvent.type(screen.getByLabelText(/Contact email/), "nope");
    await save();
    expect(screen.getByText(/Use digits, spaces/)).toBeTruthy();
    expect(screen.getByText(/Enter a valid email address/)).toBeTruthy();
    expect(api.calls).toHaveLength(0);
  });

  it("keeps typed values on a version conflict and offers the latest version", async () => {
    const api = mockApi();
    api.data.organizations[0].row_version = 5;
    const reload = vi.fn(async () => {});
    renderInTrust(<TrustProfile />, undefined, reload);
    await edit();
    await userEvent.type(screen.getByLabelText("Display name"), " Updated");
    await save();
    expect(await screen.findByText("The record was changed by someone else.")).toBeTruthy();
    expect(screen.getByLabelText("Display name")).toHaveProperty(
      "value",
      "Saraswati Vidya Mandal Updated",
    );
    await userEvent.click(screen.getByRole("button", { name: "Load the latest version" }));
    expect(reload).toHaveBeenCalled();
  });

  it("explains a refusal", async () => {
    const api = mockApi();
    api.fail("PATCH /organizations/9001", 403);
    renderInTrust(<TrustProfile />);
    await edit();
    await userEvent.type(screen.getByLabelText("Display name"), "!");
    await save();
    expect(
      await screen.findByText("You don’t have permission to change this Trust’s details."),
    ).toBeTruthy();
  });
});
