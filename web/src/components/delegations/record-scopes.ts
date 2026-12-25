/** Campus, department and academic-year records a delegation may be limited to. */

import { listDepartments, listYears } from "@/lib/api/academics";
import type { ApiResult } from "@/lib/api/client";
import { listSchoolCampuses } from "@/lib/api/organizations";

export type RecordScope = "CAMPUS" | "DEPARTMENT" | "ACADEMIC_YEAR";

export const RECORD_SCOPE_LABELS: Record<RecordScope, string> = {
  CAMPUS: "Campus",
  DEPARTMENT: "Department",
  ACADEMIC_YEAR: "Academic year",
};

export interface ScopeRecord {
  id: number;
  name: string;
  /** Only an active (or not yet closed) record can be chosen for something new. */
  open: boolean;
}

export async function loadScopeRecords(
  organizationId: number,
  schoolId: number,
  scope: RecordScope,
): Promise<ApiResult<ScopeRecord[]>> {
  if (scope === "CAMPUS") {
    const result = await listSchoolCampuses(organizationId, schoolId, 100, 0);
    if (!result.ok) return result;
    return { ...result, data: result.data.items.map((c) => ({ id: c.id, name: c.name, open: c.status === "ACTIVE" })) };
  }
  if (scope === "DEPARTMENT") {
    const result = await listDepartments(organizationId, schoolId);
    if (!result.ok) return result;
    return { ...result, data: result.data.items.map((d) => ({ id: d.id, name: d.name, open: d.status === "ACTIVE" })) };
  }
  const result = await listYears(organizationId, schoolId, 100, 0);
  if (!result.ok) return result;
  return {
    ...result,
    data: result.data.items.map((y) => ({ id: y.id, name: y.name, open: y.status !== "CLOSED" && y.status !== "ARCHIVED" })),
  };
}
