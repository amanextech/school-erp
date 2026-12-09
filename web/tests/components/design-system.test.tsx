import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RavenTealPreview } from "@/components/design-preview/raven-teal";
import {
  AppShell,
  Button,
  ConfirmationDialog,
  DataTable,
  EmptyState,
  ErrorState,
  FormField,
  Input,
  LoadingState,
  PageHeader,
  StatusBadge,
  Tabs,
} from "@/design-system";

import { mockApi } from "../support/harness";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

describe("Shared components", () => {
  it("applies Theme A unless told otherwise", () => {
    const first = render(<AppShell>x</AppShell>);
    expect(first.container.querySelector("[data-theme]")?.getAttribute("data-theme")).toBe(
      "sky-ocean",
    );
    const second = render(<AppShell theme="raven-teal">y</AppShell>);
    expect(second.container.querySelector("[data-theme]")?.getAttribute("data-theme")).toBe(
      "raven-teal",
    );
  });

  it("never submits a form with a button unless asked", async () => {
    const submitted = vi.fn((event) => event.preventDefault());
    render(
      <form onSubmit={submitted}>
        <Button>Cancel</Button>
      </form>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(submitted).not.toHaveBeenCalled();
  });

  it("ties a field to its label, hint and error", () => {
    render(
      <FormField label="Email" hint="Work address." error="Enter an email address.">
        {(props) => <Input {...props} />}
      </FormField>,
    );
    const input = screen.getByLabelText("Email");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const described = input.getAttribute("aria-describedby")!.split(" ");
    expect(described.map((id) => document.getElementById(id)?.textContent)).toEqual([
      "Work address.",
      "Enter an email address.",
    ]);
  });

  it("labels a table and its cells", () => {
    render(
      <DataTable
        label="Things"
        rows={[{ id: 1, name: "One" }]}
        rowKey={(row) => row.id}
        columns={[{ header: "Name", cell: (row) => row.name }]}
      />,
    );
    const table = within(screen.getByRole("table", { name: "Things" }));
    expect(table.getByRole("columnheader", { name: "Name" })).toBeTruthy();
    expect(table.getByText("One")).toBeTruthy();
  });

  it("marks the current tab", () => {
    render(
      <Tabs
        label="Sections"
        items={[
          { href: "/a", label: "A", current: true },
          { href: "/b", label: "B", current: false },
        ]}
      />,
    );
    expect(screen.getByRole("link", { name: "A" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "B" }).getAttribute("aria-current")).toBeNull();
  });

  it("names states in words, not only colour", () => {
    render(
      <>
        <PageHeader title="T" badge={<StatusBadge status="REVOKED" />} />
        <StatusBadge status="SOMETHING_NEW" />
      </>,
    );
    expect(screen.getByText("Removed")).toBeTruthy();
    expect(screen.getByText("SOMETHING_NEW")).toBeTruthy();
  });

  it("announces loading, empty and failed states", async () => {
    const retry = vi.fn();
    render(
      <>
        <LoadingState label="Loading schools" />
        <EmptyState title="No schools" />
        <ErrorState title="It failed" onRetry={retry} />
      </>,
    );
    expect(screen.getByRole("status", { name: "Loading schools" })).toBeTruthy();
    expect(screen.getByText("No schools")).toBeTruthy();
    expect(within(screen.getByRole("alert")).getByText("It failed")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it("confirms only when asked, and cancels without confirming", async () => {
    const confirm = vi.fn();
    const close = vi.fn();
    render(
      <ConfirmationDialog title="Sure?" confirmLabel="Yes" onConfirm={confirm} onClose={close}>
        <p>Consequence.</p>
      </ConfirmationDialog>,
    );
    const dialog = within(screen.getByRole("dialog", { name: "Sure?" }));
    await userEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    expect([confirm.mock.calls.length, close.mock.calls.length]).toEqual([0, 1]);
    await userEvent.click(dialog.getByRole("button", { name: "Yes" }));
    expect(confirm).toHaveBeenCalledOnce();
  });
});

describe("Theme B preview", () => {
  it("shows only labelled fictional records and calls no API", async () => {
    const api = mockApi();
    const { container } = render(<RavenTealPreview />);
    expect(container.querySelector("[data-theme]")?.getAttribute("data-theme")).toBe("raven-teal");
    expect(screen.getByText(/fictional demonstration\s+data/)).toBeTruthy();
    const rows = within(screen.getByRole("table", { name: "Trusts" })).getAllByRole("row");
    expect(rows.slice(1)).toHaveLength(4);
    for (const row of rows.slice(1)) expect(row.textContent).toContain("(fictional record)");
    expect(within(screen.getByRole("table")).queryByRole("link")).toBeNull();

    await userEvent.type(screen.getByLabelText("Search by name"), "lotus");
    expect(screen.getByText(/1 of 4 shown/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Deactivate a demo Trust" }));
    await userEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(screen.getByText(/nothing was deactivated/)).toBeTruthy();
    expect(api.calls).toHaveLength(0);
  });
});
