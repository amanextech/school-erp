/**
 * Campus buildings, floors and facilities (SCH-025). Mirrors docs/FOUNDATION-API-REFERENCE.md.
 * A Campus belongs to the Trust; a Campus used by several Schools is a shared Campus and the server decides who
 * may change its facilities. Retired records are kept as history and can no longer be edited.
 */

import { request } from "./client";

export type FacilityStatus = "ACTIVE" | "INACTIVE" | "RETIRED";
export const FACILITY_STATUSES: FacilityStatus[] = ["ACTIVE", "INACTIVE", "RETIRED"];

const base = (o: number, c: number) => `/organizations/${o}/campuses/${c}`;
const flag = (includeInactive: boolean) => (includeInactive ? "?include_inactive=true" : "");

export interface CampusBuilding {
  id: number;
  organization_id: number;
  campus_id: number;
  building_code: string;
  name: string;
  description: string | null;
  status: FacilityStatus;
  row_version: number;
}

export interface CampusFloor {
  id: number;
  organization_id: number;
  campus_id: number;
  building_id: number;
  floor_code: string;
  label: string;
  display_order: number;
  status: FacilityStatus;
  row_version: number;
}

export interface CampusFacility {
  id: number;
  organization_id: number;
  campus_id: number;
  building_id: number | null;
  floor_id: number | null;
  facility_code: string;
  name: string;
  facility_type: string;
  description: string | null;
  physical_capacity: number | null;
  status: FacilityStatus;
  row_version: number;
}

export const listBuildings = (o: number, c: number, includeInactive = false) =>
  request<{ items: CampusBuilding[] }>("GET", `${base(o, c)}/buildings${flag(includeInactive)}`);

export const createBuilding = (o: number, c: number, body: { building_code: string; name: string; description: string | null }) =>
  request<CampusBuilding>("POST", `${base(o, c)}/buildings`, { body });

export const updateBuilding = (
  o: number,
  c: number,
  id: number,
  expected_row_version: number,
  changes: Partial<{ name: string; description: string | null; status: FacilityStatus }>,
) => request<CampusBuilding>("PATCH", `${base(o, c)}/buildings/${id}`, { body: { expected_row_version, ...changes } });

export const listFloors = (o: number, c: number, buildingId: number, includeInactive = false) =>
  request<{ items: CampusFloor[] }>("GET", `${base(o, c)}/buildings/${buildingId}/floors${flag(includeInactive)}`);

export const createFloor = (
  o: number,
  c: number,
  buildingId: number,
  body: { floor_code: string; label: string; display_order: number },
) => request<CampusFloor>("POST", `${base(o, c)}/buildings/${buildingId}/floors`, { body });

export const updateFloor = (
  o: number,
  c: number,
  buildingId: number,
  id: number,
  expected_row_version: number,
  changes: Partial<{ label: string; display_order: number; status: FacilityStatus }>,
) => request<CampusFloor>("PATCH", `${base(o, c)}/buildings/${buildingId}/floors/${id}`, { body: { expected_row_version, ...changes } });

export const listFacilities = (o: number, c: number, q: { includeInactive?: boolean; facilityType?: string; buildingId?: number } = {}) => {
  const search = new URLSearchParams();
  if (q.includeInactive) search.set("include_inactive", "true");
  if (q.facilityType) search.set("facility_type", q.facilityType);
  if (q.buildingId) search.set("building_id", String(q.buildingId));
  const text = search.toString();
  return request<{ items: CampusFacility[] }>("GET", `${base(o, c)}/facilities${text ? `?${text}` : ""}`);
};

export interface FacilityFields {
  facility_code: string;
  name: string;
  facility_type: string;
  building_id: number | null;
  floor_id: number | null;
  description: string | null;
  physical_capacity: number | null;
}

export const createFacility = (o: number, c: number, body: FacilityFields) =>
  request<CampusFacility>("POST", `${base(o, c)}/facilities`, { body });

/** Only the fields present are changed. Code, building and floor are fixed once recorded. */
export const updateFacility = (
  o: number,
  c: number,
  id: number,
  expected_row_version: number,
  changes: Partial<{
    name: string;
    facility_type: string;
    description: string | null;
    physical_capacity: number;
    clear_physical_capacity: boolean;
    status: FacilityStatus;
  }>,
) => request<CampusFacility>("PATCH", `${base(o, c)}/facilities/${id}`, { body: { expected_row_version, ...changes } });
