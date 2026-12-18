"use client";

import { useState } from "react";

import { ConfirmDialog } from "@/components/api-states";
import { Badge, Button, type BadgeTone } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import type { MasterStatus } from "@/lib/api/curriculum";

const STATUS: Record<MasterStatus, [BadgeTone, string]> = {
  ACTIVE: ["green", "Active"],
  INACTIVE: ["amber", "Inactive"],
  RETIRED: ["grey", "Retired"],
};

export const StatusBadge = ({ status }: { status: MasterStatus }) => <Badge tone={STATUS[status][0]}>{STATUS[status][1]}</Badge>;

/** Deactivate, retire or reactivate a School master record. Nothing is deleted. */
export function LifecycleButtons<T extends { status: MasterStatus; name: string }>({
  record,
  kind,
  forbidden,
  action,
  onDone,
  onConflict,
}: {
  record: T;
  kind: string;
  forbidden: string;
  action: (status: MasterStatus) => Promise<ApiResult<T>>;
  onDone: (saved: T) => void;
  onConflict: () => void;
}) {
  const [to, setTo] = useState<MasterStatus | null>(null);
  const verb = to === "ACTIVE" ? "Reactivate" : to === "INACTIVE" ? "Deactivate" : "Retire";
  const button = (status: MasterStatus, label: string) => (
    <Button variant={status === "RETIRED" ? "danger" : "secondary"} onClick={() => setTo(status)} aria-label={`${label} ${record.name}`}>
      {label}
    </Button>
  );
  return (
    <>
      {record.status === "ACTIVE" ? button("INACTIVE", "Deactivate") : button("ACTIVE", "Reactivate")}
      {record.status !== "RETIRED" && button("RETIRED", "Retire")}
      {to && (
        <ConfirmDialog
          title={`${verb} ${kind}`}
          confirmLabel={`${verb} ${kind}`}
          danger={to !== "ACTIVE"}
          action={() => action(to)}
          forbidden={forbidden}
          onDone={(saved) => {
            setTo(null);
            onDone(saved);
          }}
          onClose={() => setTo(null)}
          onConflict={onConflict}
        >
          <strong>{record.name}</strong>:{" "}
          {to === "ACTIVE"
            ? "It can be chosen again."
            : "It can no longer be newly chosen. Curriculum already recorded with it stays as it is."}
        </ConfirmDialog>
      )}
    </>
  );
}
