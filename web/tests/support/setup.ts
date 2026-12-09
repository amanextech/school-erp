import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { forgetCsrfToken, rememberSession, sessionState } from "@/lib/api/client";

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
  sessionState.reset();
  rememberSession(null);
  forgetCsrfToken();
  vi.unstubAllGlobals();
});
