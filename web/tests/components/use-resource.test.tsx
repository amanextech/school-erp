import { act, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { ApiResult } from "@/lib/api/client";
import { useResource } from "@/lib/use-resource";

/** PRE-COMMIT-HEALTH-001 / REL-001: one request per mount; explicit reloads always ask again. */

function Probe({ load, onReload }: { load: () => Promise<ApiResult<number>>; onReload: (reload: () => void) => void }) {
  const { resource, reload } = useResource(load, "probe");
  onReload(() => void reload());
  return <p>{resource.state === "ready" ? `value ${resource.data}` : resource.state}</p>;
}

describe("useResource", () => {
  it("sends one request when Strict Mode mounts the screen twice", async () => {
    let calls = 0;
    const load = vi.fn(async (): Promise<ApiResult<number>> => ({ ok: true, data: ++calls }));
    render(
      <StrictMode>
        <Probe load={load} onReload={() => {}} />
      </StrictMode>,
    );
    expect(await screen.findByText("value 1")).toBeTruthy();
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("asks the server again on an explicit reload, even while a mount request is pending", async () => {
    let calls = 0;
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    const load = vi.fn(async (): Promise<ApiResult<number>> => {
      const mine = ++calls;
      if (mine === 1) await gate;
      return { ok: true, data: mine };
    });
    let reload: () => void = () => {};
    render(<Probe load={load} onReload={(r) => (reload = r)} />);
    act(() => reload());
    await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("value 2")).toBeTruthy();
    // The older mount answer arrives late and does not overwrite the fresh one.
    await act(async () => release());
    expect(screen.getByText("value 2")).toBeTruthy();
  });
});
