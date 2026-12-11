"use client";

import Link from "next/link";

import { PUBLIC_LEGAL_DOCUMENTS } from "@/components/legal/legal-catalog";
import {
  Badge,
  Card,
  EmptyState,
  Notice,
  PageHeader,
  buttonClass,
  linkClass,
} from "@/design-system";
import { useAccess } from "@/lib/session";

import { WorkspaceFrame, type WorkspaceNavGroup } from "./workspace-frame";

/**
 * Platform Owner / Operator landing workspace (/platform).
 * Never exposes institutional customer records; shows only verified platform capabilities.
 */
export function PlatformWorkspace() {
  const { me, isPlatformOperator, isPlatformOwner } = useAccess();
  if (!me) return null;

  if (!isPlatformOperator) {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        <Notice tone="error">
          Platform administration access is restricted to activated platform operators.
        </Notice>
        <Link href="/dashboard" className={buttonClass("secondary")}>
          Return to your dashboard
        </Link>
      </div>
    );
  }

  if (me.platform_activation_pending) {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        <PageHeader
          accent
          title="Platform Administration"
          description="Verify your platform email address before using operator capabilities."
        />
        <Notice tone="warning">
          Your platform operator account requires email verification before platform authority is
          active.
        </Notice>
        <Link href="/account/contacts" className={buttonClass("primary")}>
          Verify email address
        </Link>
      </div>
    );
  }

  const navGroups: WorkspaceNavGroup[] = [
    {
      heading: "Platform",
      items: [
        { label: "Overview", href: "/platform", current: true },
        ...(isPlatformOwner
          ? [
              { label: "Organizations & Trusts", href: "/trusts/platform" },
              { label: "Register Trust", href: "/trusts/new" },
              { label: "Onboard School", href: "/trusts/onboard-school" },
            ]
          : []),
        { label: "My Account", href: "/account" },
      ],
    },
    {
      heading: "Upcoming",
      items: [
        { label: "Operators", statusLabel: "Planned" },
        { label: "Legal Editor", statusLabel: "API only" },
        { label: "Support Console", statusLabel: "Planned" },
        { label: "Configuration", statusLabel: "Planned" },
      ],
    },
  ];

  return (
    <WorkspaceFrame sidebarLabel="Platform navigation" groups={navGroups}>
      <PageHeader
        accent
        title="Platform Administration"
        description="Operational overview for VEENAKSHARA platform operators. Customer student and staff records remain isolated."
        badge={<Badge tone="blue">Platform Operator</Badge>}
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <Card title="Organizations and Trusts">
          <p className="text-sm leading-6 text-secondary">
            Register educational trusts, onboard standalone schools, manage Trust activation
            status, and appoint first Super Administrators.
          </p>
          {isPlatformOwner ? (
            <div className="mt-4 flex flex-wrap gap-2">
              <Link href="/trusts/platform" className={buttonClass("primary")}>
                Manage Trust lifecycle
              </Link>
              <Link href="/trusts/new" className={buttonClass("secondary")}>
                Register Trust
              </Link>
              <Link href="/trusts/onboard-school" className={buttonClass("secondary")}>
                Onboard school
              </Link>
            </div>
          ) : (
            <p className="mt-3 text-xs text-secondary">
              Trust registration and lifecycle actions require the Platform Owner role.
            </p>
          )}
        </Card>

        <Card title="Platform Operators">
          <dl className="space-y-2 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <dt className="text-secondary">Signed-in operator</dt>
              <dd className="font-medium text-heading">
                {me.user.login_email ?? me.user.username ?? "Operator"}
              </dd>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <dt className="text-secondary">Active platform roles</dt>
              <dd className="flex flex-wrap gap-1.5">
                {me.platform_roles.map((role) => (
                  <Badge key={role} tone="green">
                    {role}
                  </Badge>
                ))}
              </dd>
            </div>
          </dl>
          <p className="mt-4 text-xs text-secondary">
            Operator provisioning and role management are currently performed via the platform CLI.
            Operator administration UI is planned for a future milestone.
          </p>
        </Card>

        <Card title="Legal Documents">
          <p className="text-sm leading-6 text-secondary">
            Public legal policy pages are live for evaluation. Drafting and publishing new versions
            is currently handled through the backend legal workflow.
          </p>
          <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs">
            {PUBLIC_LEGAL_DOCUMENTS.slice(0, 4).map((doc) => (
              <li key={doc.code}>
                <Link href={doc.href} className={linkClass}>
                  {doc.label}
                </Link>
              </li>
            ))}
          </ul>
        </Card>

        <Card title="Support and Security">
          <p className="text-sm leading-6 text-secondary">
            Platform operators hold no standing tenant memberships. Customer-data access requires an
            explicit, time-bounded support grant from the institution.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href="/account/security" className={buttonClass("secondary")}>
              Password & security
            </Link>
            <Link href="/account/sessions" className={buttonClass("secondary")}>
              Active sessions
            </Link>
          </div>
        </Card>
      </div>

      <Card title="Platform Configuration">
        <EmptyState title="Configuration console not yet enabled">
          Platform-wide settings, package catalogues, and subscription entitlements will appear here
          once those backend modules are authorized and built.
        </EmptyState>
      </Card>
    </WorkspaceFrame>
  );
}
