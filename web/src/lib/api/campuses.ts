/**
 * Campus records (SCH-007). Mirrors docs/FOUNDATION-API-REFERENCE.md ("Campuses").
 * A Campus belongs to the Trust. Who may change it, including a shared Campus, is decided by the server.
 * The School-scoped reads (`listSchoolCampuses`, `getSchoolCampus`) stay in `organizations.ts`.
 */

import { request, type ApiResult, type Page } from "./client";
import type { Campus } from "./organizations";

const base = (o: number) => `/organizations/${o}/campuses`;

export type CampusStatus = "ACTIVE" | "INACTIVE";

export interface CampusFields {
  name: string;
  campus_code: string | null;
  address: Record<string, unknown> | null;
}

export const listCampuses = (
  organizationId: number,
  params: { status?: CampusStatus | ""; limit?: number; offset?: number } = {},
): Promise<ApiResult<Page<Campus>>> => {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  search.set("limit", String(params.limit ?? 20));
  search.set("offset", String(params.offset ?? 0));
  return request<Page<Campus>>("GET", `${base(organizationId)}?${search}`);
};

export const getCampus = (organizationId: number, campusId: number) =>
  request<Campus>("GET", `${base(organizationId)}/${campusId}`);

export const createCampus = (organizationId: number, body: CampusFields) =>
  request<Campus>("POST", base(organizationId), { body });

/** Only the fields present are changed; `expected_row_version` guards against a concurrent edit. */
export const updateCampus = (
  organizationId: number,
  campusId: number,
  expected_row_version: number,
  changes: Partial<{
    name: string;
    campus_code: string | null;
    address: Record<string, unknown> | null;
    status: CampusStatus;
  }>,
) =>
  request<Campus>("PATCH", `${base(organizationId)}/${campusId}`, {
    body: { expected_row_version, ...changes },
  });
