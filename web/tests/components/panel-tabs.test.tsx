import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { PanelTabs, TabPanel } from "@/design-system";

const TABS = [
  { id: "one", label: "One" },
  { id: "two", label: "Two" },
  { id: "three", label: "Three" },
] as const;

function Harness({ onPick }: { onPick?: (id: string) => void }) {
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("one");
  return (
    <>
      <PanelTabs
        label="Sample sections"
        idPrefix="s"
        tabs={TABS}
        value={tab}
        onChange={(id) => {
          setTab(id);
          onPick?.(id);
        }}
      />
      <TabPanel idPrefix="s" id={tab}>
        Panel {tab}
      </TabPanel>
    </>
  );
}

describe("PanelTabs", () => {
  it("exposes tablist, tab and tabpanel semantics with the selected tab alone in the tab order", () => {
    render(<Harness />);
    expect(screen.getByRole("tablist", { name: "Sample sections" })).toBeTruthy();
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((t) => t.getAttribute("aria-selected"))).toEqual(["true", "false", "false"]);
    expect(tabs.map((t) => t.tabIndex)).toEqual([0, -1, -1]);
    expect(tabs[0].id).toBe("s-tab-one");
    expect(tabs[0].getAttribute("aria-controls")).toBe("s-panel-one");
    const panel = screen.getByRole("tabpanel");
    expect(panel.id).toBe("s-panel-one");
    expect(panel.getAttribute("aria-labelledby")).toBe("s-tab-one");
  });

  it("selects on click", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("tab", { name: "Two" }));
    expect(screen.getByRole("tab", { name: "Two" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tabpanel").textContent).toBe("Panel two");
  });

  it("moves selection and focus with the arrow keys, wrapping at both ends, and with Home and End", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    screen.getByRole("tab", { name: "One" }).focus();
    await user.keyboard("{ArrowLeft}");
    expect(document.activeElement?.id).toBe("s-tab-three");
    expect(screen.getByRole("tabpanel").textContent).toBe("Panel three");
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement?.id).toBe("s-tab-one");
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement?.id).toBe("s-tab-two");
    await user.keyboard("{End}");
    expect(document.activeElement?.id).toBe("s-tab-three");
    await user.keyboard("{Home}");
    expect(document.activeElement?.id).toBe("s-tab-one");
  });

  it("ignores other keys", async () => {
    const user = userEvent.setup();
    const picks: string[] = [];
    render(<Harness onPick={(id) => picks.push(id)} />);
    screen.getByRole("tab", { name: "One" }).focus();
    await user.keyboard("a{ArrowDown}");
    expect(picks).toEqual([]);
  });
});
