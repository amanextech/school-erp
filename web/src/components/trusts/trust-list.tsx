"use client";

import Link from "next/link";

import { ResourceView } from "@/components/api-states";
import { EmptyState, PageHeader, linkClass } from "@/design-system";
import { listOrganizations } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { MyInvitations } from "./my-invitations";
import { PlatformActivationPending } from "./require";
import { TrustRecords } from "./trust-records";

export function TrustList() {
  const { isPlatformOperator, me } = useAccess();
  if (me?.platform_activation_pending) return <PlatformActivationPending />;
  // A platform account holds no Trust membership, and this screen has no support access.
  if (isPlatformOperator) {
    return (
      <EmptyState title="Trust records are private to each Trust">
        Platform accounts do not open Trust records. Platform owners can{" "}
        <Link href="/trusts/platform" className={linkClass}>
          manage Trust status
        </Link>
        .
      </EmptyState>
    );
  }
  return <Records />;
}

function Records() {
  const { resource, retry, reload } = useResource(listOrganizations, "organizations");

  return (
    <div className="space-y-4">
      <PageHeader title="Organizations" description="Trusts and standalone schools you are authorised to see." />
      <MyInvitations onAccepted={() => void reload()} />
      <ResourceView resource={resource} onRetry={retry} label="Loading Trusts">
        {(trusts) =>
          trusts.length === 0 ? (
            <EmptyState title="No Trusts to show">
              Your account has no access to any active Trust. Ask a Trust Super Administrator to
              give you access.
            </EmptyState>
          ) : (
            <TrustRecords
              trusts={trusts}
              hrefFor={(trust) => `/trusts/${trust.id}`}
              note="Deactivated Trusts are not listed."
            />
          )
        }
      </ResourceView>
    </div>
  );
}
