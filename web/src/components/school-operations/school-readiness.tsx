"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { useTrust } from "@/components/trusts/trust-shell";
import {
  Button,
  DataTable,
  DetailList,
  EmptyState,
  FormField,
  Notice,
  PageHeader,
  Section,
  Select,
  StatusBadge,
  linkClass,
} from "@/design-system";
import { getSchoolReadiness, type ReadinessRule } from "@/lib/api/foundation-ops";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

interface RemediationTarget {
  label: string;
  href: (orgId: number, schoolId: number) => string;
  permission: string;
}

const REMEDIATION_BY_CAPABILITY: Record<string, RemediationTarget> = {
  "school.profile": {
    label: "Open School Profile",
    href: (o, s) => `/trusts/${o}/schools/${s}`,
    permission: "school.view",
  },
  "school.governing_principal": {
    label: "Open Role Assignments",
    href: (o) => `/trusts/${o}/assignments`,
    permission: "role.view",
  },
  "school.campuses": {
    label: "Open Campuses",
    href: (o, s) => `/trusts/${o}/schools/${s}/campuses`,
    permission: "campus.view",
  },
  "campus.facilities": {
    label: "Open Campuses",
    href: (o, s) => `/trusts/${o}/schools/${s}/campuses`,
    permission: "campus.view",
  },
  "academics.configs": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "academics.years": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "academics.mediums": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "academics.curriculum": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "academics.working_patterns": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "academics.associations": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "academics.capacity": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "academics.progression": {
    label: "Open Academic Setup",
    href: (o, s) => `/trusts/${o}/schools/${s}/academic-setup`,
    permission: "academic.view",
  },
  "school.policies": {
    label: "Open School Settings",
    href: (o, s) => `/trusts/${o}/schools/${s}/settings`,
    permission: "policy.view",
  },
  "school.regulatory": {
    label: "Open Regulatory Profile",
    href: (o, s) => `/trusts/${o}/schools/${s}/regulatory-profile`,
    permission: "school_regulatory.view",
  },
  "school.committees": {
    label: "Open Committees",
    href: (o, s) => `/trusts/${o}/schools/${s}/committees`,
    permission: "committee.view",
  },
  "school.documents": {
    label: "Open Compliance Documents",
    href: (o, s) => `/trusts/${o}/schools/${s}/documents`,
    permission: "document.view",
  },
  "school.branding": {
    label: "Open School Branding",
    href: (o, s) => `/trusts/${o}/schools/${s}/branding`,
    permission: "branding.view",
  },
  "school.numbering": {
    label: "Open Numbering Schemes",
    href: (o, s) => `/trusts/${o}/schools/${s}/numbering`,
    permission: "numbering.view",
  },
  "school.access": {
    label: "Open Role Assignments",
    href: (o) => `/trusts/${o}/assignments`,
    permission: "role.view",
  },
};

const CATEGORIES = [
  "",
  "IDENTITY",
  "GOVERNANCE",
  "CAMPUS",
  "ACADEMICS",
  "OPERATIONS",
  "FACILITIES",
  "CAPACITY",
  "POLICIES",
  "COMPLIANCE",
  "ACCESS",
] as const;

function sortRulesIncompleteFirst(rules: ReadinessRule[]): ReadinessRule[] {
  const rank = (status: string) =>
    status === "INCOMPLETE" ? 0 : status === "RESTRICTED" ? 1 : 2;
  return [...rules].sort((a, b) => rank(a.status) - rank(b.status));
}

export function SchoolReadinessView() {
  const { trust } = useTrust();
  const { schoolId: schoolIdParam } = useParams<{ schoolId: string }>();
  const schoolId = Number(schoolIdParam);
  const { can } = useAccess(trust.id);

  if (!Number.isSafeInteger(schoolId) || schoolId <= 0) {
    return <Notice tone="error">This School address is not valid.</Notice>;
  }

  return (
    <SchoolReadinessPanel
      key={`${trust.id}-${schoolId}`}
      orgId={trust.id}
      schoolId={schoolId}
      trustName={trust.display_name}
      can={can}
    />
  );
}

function SchoolReadinessPanel({
  orgId,
  schoolId,
  trustName,
  can,
}: {
  orgId: number;
  schoolId: number;
  trustName: string;
  can: (code: string, schoolId?: number | null) => boolean;
}) {
  const [category, setCategory] = useState("");
  const readiness = useResource(
    () => getSchoolReadiness(orgId, schoolId, category || undefined),
    `school-readiness-${orgId}-${schoolId}-${category}`,
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title="School Setup Readiness"
        description={`Backend-calculated onboarding and setup checklist for School #${schoolId} under ${trustName}.`}
        actions={
          <Button variant="secondary" onClick={readiness.reload}>
            Refresh readiness
          </Button>
        }
      />

      <Notice>
        <strong>Readiness boundary:</strong> This checklist is derived from current School records
        by the backend. It is not a certification of regulatory compliance, security, production
        readiness, or future modules (Admissions, Student Management, Student Fees).
      </Notice>

      <ResourceView
        resource={readiness.resource}
        onRetry={readiness.retry}
        label="Loading School setup readiness"
      >
        {(data) => {
          const s = data.summary;
          const ordered = sortRulesIncompleteFirst(data.rules);
          return (
            <div className="space-y-4">
              <Section
                title="Overall readiness summary"
                description="Calculated by the server from authoritative School records."
              >
                <DetailList
                  items={[
                    [
                      "Mandatory checks ready",
                      s.overall_mandatory_ready ? "Yes — all mandatory checks complete" : "No — action required",
                    ],
                    ["Mandatory completed", `${s.mandatory_complete} of ${s.mandatory_total}`],
                    ["Recommended completed", `${s.recommended_complete} of ${s.recommended_total}`],
                    ["Optional completed", `${s.optional_complete} of ${s.optional_total}`],
                    ["Restricted (insufficient access)", String(s.restricted_count)],
                  ]}
                />
              </Section>

              <Section
                title="Readiness checklist"
                description="Incomplete checks appear first. Remediation links respect your assigned permissions."
              >
                <div className="mb-3 flex flex-wrap gap-3">
                  <FormField label="Category">
                    {(props) => (
                      <Select
                        {...props}
                        value={category}
                        onChange={(e) => setCategory(e.target.value)}
                      >
                        {CATEGORIES.map((c) => (
                          <option key={c || "all"} value={c}>
                            {c ? c : "All categories"}
                          </option>
                        ))}
                      </Select>
                    )}
                  </FormField>
                </div>

                {ordered.length === 0 ? (
                  <EmptyState title="No checks in this category">
                    Select another category or clear the filter to view all readiness checks.
                  </EmptyState>
                ) : (
                  <DataTable
                    label="School setup readiness checklist"
                    rows={ordered}
                    rowKey={(row) => row.rule_id}
                    columns={[
                      {
                        header: "Check",
                        cell: (row) => (
                          <div>
                            <div className="font-medium text-heading">{row.description}</div>
                            <div className="text-xs text-secondary">
                              {row.rule_id} · {row.category} · {row.applicability}
                            </div>
                          </div>
                        ),
                      },
                      {
                        header: "Status",
                        cell: (row) => <StatusBadge status={row.status} />,
                        nowrap: true,
                      },
                      {
                        header: "Evidence / Missing requirement",
                        cell: (row) => (
                          <div className="space-y-1 text-sm">
                            <div className="text-primary">{row.evidence_summary}</div>
                            {row.missing_requirement && (
                              <div className="text-xs text-secondary">
                                Missing: {row.missing_requirement}
                              </div>
                            )}
                            {row.recommended_action && (
                              <div className="text-xs text-secondary">
                                Action: {row.recommended_action}
                              </div>
                            )}
                          </div>
                        ),
                      },
                      {
                        header: "Remediation",
                        cell: (row) => {
                          if (row.status === "RESTRICTED") {
                            return (
                              <span className="text-xs text-secondary">
                                Restricted (insufficient permission)
                              </span>
                            );
                          }
                          const target = REMEDIATION_BY_CAPABILITY[row.capability_id];
                          if (!target) {
                            return <span className="text-xs text-secondary">—</span>;
                          }
                          if (!can(target.permission, schoolId)) {
                            return (
                              <span className="text-xs text-secondary">
                                Read-only (requires {target.permission})
                              </span>
                            );
                          }
                          return (
                            <Link href={target.href(orgId, schoolId)} className={linkClass}>
                              {target.label}
                            </Link>
                          );
                        },
                      },
                    ]}
                  />
                )}
              </Section>
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}
