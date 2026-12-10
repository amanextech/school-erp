"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, PageHeader, StatusBadge } from "@/design-system";
import { listSessions, revokeSession, type SessionSummary } from "@/lib/api/auth";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

const METHOD: Record<string, string> = {
  PASSWORD: "Password",
  MOBILE_OTP: "Mobile code",
  EMAIL_OTP: "Email code",
  EXTERNAL_IDP: "Single sign-on",
};

export function Sessions() {
  const { resource, reload, retry } = useResource(listSessions, "sessions");
  const [target, setTarget] = useState<SessionSummary | null>(null);
  const router = useRouter();
  const { retry: refreshSession } = useSession();

  return (
    <div className="space-y-4">
      <PageHeader
        title="Where you are signed in"
        description="Sign out any device or browser you do not recognise."
      />
      <ResourceView resource={resource} onRetry={retry} label="Loading sessions">
        {({ items }) =>
          items.length === 0 ? (
            <EmptyState title="No active sessions" />
          ) : (
            <DataTable
              label="Active sessions"
              rows={items}
              rowKey={(row) => row.id}
              columns={[
                {
                  header: "Session",
                  cell: (row) => (
                    <span className="flex flex-wrap items-center justify-end gap-2 md:justify-start">
                      {METHOD[row.auth_method ?? ""] ?? "Sign-in"}
                      {row.is_current && <Badge tone="blue">This device</Badge>}
                    </span>
                  ),
                },
                { header: "Signed in", cell: (row) => formatDateTime(row.issued_at) },
                {
                  header: "Last active",
                  cell: (row) => formatDateTime(row.last_activity_at),
                },
                { header: "Status", cell: (row) => <StatusBadge status={row.status} /> },
                {
                  header: "Actions",
                  align: "right",
                  cell: (row) => (
                    <Button variant="subtle" onClick={() => setTarget(row)}>
                      {row.is_current ? "Sign out here" : "Sign out"}
                    </Button>
                  ),
                },
              ]}
            />
          )
        }
      </ResourceView>
      {target && (
        <ConfirmDialog
          title={target.is_current ? "Sign out of this device?" : "Sign out this session?"}
          confirmLabel="Sign out"
          danger
          action={() => revokeSession(target.id)}
          onClose={() => setTarget(null)}
          onDone={() => {
            const wasCurrent = target.is_current;
            setTarget(null);
            if (wasCurrent) {
              // This browser's own session is gone: leave the private area.
              refreshSession();
              router.replace("/login");
            } else {
              void reload();
            }
          }}
        >
          {target.is_current
            ? "You will be signed out here and taken to the sign-in page."
            : "That device or browser will have to sign in again."}
        </ConfirmDialog>
      )}
    </div>
  );
}
