"use client";

/**
 * The one "confirm it is you" dialog. It answers any request the server refused for want
 * of recent confirmation (lib/api/client.ts), on user, institution and Platform screens,
 * so no screen keeps its own copy of the step or sends the operation twice.
 */

import { useEffect, useRef, useState } from "react";

import { ReauthOptions } from "@/components/account/reauth";
import { Button, Dialog } from "@/design-system";
import { setProofPrompt } from "@/lib/api/client";

export function ReauthPrompt() {
  const [code, setCode] = useState<string | null>(null);
  const answer = useRef<((confirmed: boolean) => void) | null>(null);

  useEffect(() => {
    const unregister = setProofPrompt(
      (reason) =>
        new Promise<boolean>((resolve) => {
          answer.current = resolve;
          setCode(reason);
        }),
    );
    return () => {
      unregister();
      answer.current?.(false);
      answer.current = null;
    };
  }, []);

  function finish(confirmed: boolean) {
    setCode(null);
    answer.current?.(confirmed);
    answer.current = null;
  }

  if (!code) return null;
  return (
    <Dialog title="Confirm it is you" onClose={() => finish(false)}>
      <p className="text-sm text-secondary">
        {code === "STRONGER_PROOF_REQUIRED"
          ? "A text message code is not enough for this. Confirm with your password or an email code."
          : "This is a sensitive action. Confirm your identity and it will continue."}
      </p>
      <ReauthOptions stronger={code === "STRONGER_PROOF_REQUIRED"} onDone={() => finish(true)} />
      <div className="flex justify-end">
        <Button onClick={() => finish(false)}>Cancel</Button>
      </div>
    </Dialog>
  );
}
