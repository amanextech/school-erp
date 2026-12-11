"use client";

/**
 * The one Cloudflare Turnstile integration (SEC-BOT-001), in Managed mode: Cloudflare
 * decides whether a visible interaction is needed; most people see only a short check.
 *
 * Tokens are single use and expire after five minutes, so each submission takes the
 * current token and the widget is reset straight away for the next one. Nothing is
 * stored; the server verifies every token with Cloudflare before doing any work.
 */

import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";

import { Button } from "@/design-system";
import { loadTurnstile, turnstileSiteKey, type TurnstileAction, type TurnstileApi } from "@/lib/turnstile";

type CheckState = "loading" | "waiting" | "verified" | "expired" | "error" | "unavailable";

const STATUS: Record<CheckState, string> = {
  loading: "Loading the automated-access check…",
  waiting: "Complete the automated-access check to continue.",
  verified: "Automated-access check complete.",
  expired: "The automated-access check expired and is refreshing. Wait a moment, then continue.",
  error:
    "The automated-access check could not be completed. Check your connection, then try the check again.",
  unavailable:
    "The automated-access check could not load. Check your connection or any content blocker, then try again.",
};

export interface BotCheckHandle {
  reset: () => void;
}

function BotCheck({
  action,
  onToken,
  handleRef,
}: {
  action: TurnstileAction;
  onToken: (token: string | null) => void;
  handleRef: RefObject<BotCheckHandle | null>;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<CheckState>("loading");
  const [attempt, setAttempt] = useState(0);
  // The latest callback, so the widget never calls a stale one.
  const tokenSink = useRef(onToken);
  useEffect(() => {
    tokenSink.current = onToken;
  }, [onToken]);

  useEffect(() => {
    let api: TurnstileApi | null = null;
    let widgetId: string | undefined;
    let cancelled = false;

    loadTurnstile()
      .then((loaded) => {
        if (cancelled || !container.current) return;
        api = loaded;
        setState("waiting");
        widgetId = loaded.render(container.current, {
          sitekey: turnstileSiteKey(),
          action,
          theme: "light",
          size: "flexible",
          language: "auto",
          retry: "auto",
          "refresh-expired": "auto",
          "refresh-timeout": "auto",
          // The token goes in a request header, never in a form field.
          "response-field": false,
          callback: (token) => {
            setState("verified");
            tokenSink.current(token);
          },
          "expired-callback": () => {
            setState("expired");
            tokenSink.current(null);
          },
          "timeout-callback": () => {
            setState("waiting");
            tokenSink.current(null);
          },
          "error-callback": () => {
            setState("error");
            tokenSink.current(null);
            return true; // handled here: the person is told and can try again
          },
        });
        handleRef.current = {
          reset: () => {
            tokenSink.current(null);
            setState("waiting");
            if (api && widgetId !== undefined) api.reset(widgetId);
          },
        };
      })
      .catch(() => {
        if (!cancelled) setState("unavailable");
      });

    return () => {
      cancelled = true;
      handleRef.current = null;
      if (api && widgetId !== undefined) api.remove(widgetId);
    };
  }, [action, attempt, handleRef]);

  const failed = state === "error" || state === "unavailable";

  return (
    <div className="space-y-2" data-testid="bot-check">
      <div ref={container} className="min-h-[65px] w-full" />
      <p
        role={failed ? "alert" : "status"}
        aria-live={failed ? "assertive" : "polite"}
        className={failed ? "text-sm text-danger" : "text-sm text-secondary"}
      >
        {STATUS[state]}
      </p>
      {failed && (
        <Button
          onClick={() => {
            tokenSink.current(null);
            setState("loading");
            setAttempt((n) => n + 1);
          }}
        >
          Try the check again
        </Button>
      )}
    </div>
  );
}

/**
 * Bot protection for one public journey. When no site key is configured, `widget` is
 * null, `ready` is true and `take()` returns null (no header is sent).
 */
export function useBotCheck(action: TurnstileAction): {
  enabled: boolean;
  widget: ReactNode;
  ready: boolean;
  take: () => string | null;
} {
  const enabled = turnstileSiteKey() !== "";
  const [token, setToken] = useState<string | null>(null);
  const handle = useRef<BotCheckHandle | null>(null);
  return {
    enabled,
    widget: enabled ? <BotCheck action={action} onToken={setToken} handleRef={handle} /> : null,
    ready: !enabled || token !== null,
    take() {
      if (!enabled) return null;
      const current = token;
      // Single use: the next submission must get a fresh token.
      handle.current?.reset();
      setToken(null);
      return current;
    },
  };
}
