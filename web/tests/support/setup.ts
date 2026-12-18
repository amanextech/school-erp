import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { forgetCsrfToken, rememberSession, sessionState, workspaceContext } from "@/lib/api/client";

// jsdom does not implement modal dialogs.
if (typeof HTMLDialogElement !== "undefined") {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute("open");
  };
}

afterEach(() => {
  cleanup();
  workspaceContext.require(false);
  workspaceContext.clear();
  // Suites that declare the node environment have no window.
  if (typeof window !== "undefined") window.sessionStorage.clear();
  sessionState.reset();
  rememberSession(null);
  forgetCsrfToken();
  vi.unstubAllGlobals();
});
