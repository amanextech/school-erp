"use client";

import Link from "next/link";
import { useState } from "react";

import {
  Button,
  DataTable,
  EmptyState,
  FormField,
  Input,
  Select,
  StatusBadge,
  linkClass,
} from "@/design-system";
import type { Organization } from "@/lib/api/organizations";
import { formatDate } from "@/lib/format";
import { typeLabel } from "@/lib/organization";

export type TrustSummary = Pick<
  Organization,
  "id" | "display_name" | "legal_name" | "status" | "timezone" | "updated_at"
> &
  Partial<Pick<Organization, "organization_type">>;

/** The searchable list of Trusts. It shows what it is given and loads nothing. */
export function TrustRecords({
  trusts,
  hrefFor,
  note,
}: {
  trusts: TrustSummary[];
  /** Left out where a record cannot be opened. */
  hrefFor?: (trust: TrustSummary) => string;
  note?: string;
}) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");

  const term = search.trim().toLocaleLowerCase();
  const shown = trusts.filter(
    (trust) =>
      (!status || trust.status === status) &&
      (!term || `${trust.display_name} ${trust.legal_name}`.toLocaleLowerCase().includes(term)),
  );

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
        <FormField label="Search by name">
          {(props) => (
            <Input
              {...props}
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Status">
          {(props) => (
            <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All</option>
              <option value="ACTIVE">Active</option>
              <option value="INACTIVE">Inactive</option>
            </Select>
          )}
        </FormField>
      </div>
      <p role="status" className="text-xs text-secondary">
        {shown.length} of {trusts.length} shown.{note ? ` ${note}` : ""}
      </p>
      {shown.length === 0 ? (
        <EmptyState title="No matching Trusts">
          <Button
            onClick={() => {
              setSearch("");
              setStatus("");
            }}
          >
            Clear filters
          </Button>
        </EmptyState>
      ) : (
        <DataTable
          label="Organizations"
          rows={shown}
          rowKey={(trust) => trust.id}
          columns={[
            {
              header: "Organization",
              cell: (trust) => (
                <>
                  {hrefFor ? (
                    <Link href={hrefFor(trust)} className={linkClass}>
                      {trust.display_name}
                    </Link>
                  ) : (
                    <span className="font-semibold text-heading">{trust.display_name}</span>
                  )}
                  <span className="block text-xs text-secondary">{trust.legal_name}</span>
                </>
              ),
            },
            { header: "Type", cell: (trust) => typeLabel(trust.organization_type) },
            { header: "Status", cell: (trust) => <StatusBadge status={trust.status} /> },
            { header: "Time zone", cell: (trust) => trust.timezone },
            { header: "Last updated", cell: (trust) => formatDate(trust.updated_at), nowrap: true },
          ]}
        />
      )}
    </>
  );
}
