"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  FormField,
  Input,
  Notice,
  Pagination,
  Section,
  Select,
  StatusBadge,
  linkClass,
} from "@/design-system";
import {
  getConfig,
  listYears,
  type AcademicYear,
  type ConfigDetail,
} from "@/lib/api/academics";
import { listSchoolCampuses } from "@/lib/api/organizations";
import { searchStudents, type StudentFilters, type StudentHit, type StudentSort } from "@/lib/api/students";
import { useResource } from "@/lib/use-resource";

import { NotPermitted, PERM, useStudentScope } from "./common";

const LIMIT = 25;

type Applied = {
  q: string;
  adm: string;
  gr: string;
  rs: "" | "ACTIVE" | "ENDED";
  ay: string;
  cls: string;
  sec: string;
  str: string;
  camp: string;
  sort: StudentSort;
  off: number;
};

const KEYS = ["q", "adm", "gr", "rs", "ay", "cls", "sec", "str", "camp", "sort"] as const;

function readParams(search: URLSearchParams): Applied {
  const get = (key: string) => search.get(key) ?? "";
  const sort = get("sort");
  const rs = get("rs");
  const off = Number(get("off"));
  return {
    q: get("q"),
    adm: get("adm"),
    gr: get("gr"),
    rs: rs === "ACTIVE" || rs === "ENDED" ? rs : "",
    ay: get("ay"),
    cls: get("cls"),
    sec: get("sec"),
    str: get("str"),
    camp: get("camp"),
    sort: sort === "admission_no" || sort === "gr_no" || sort === "student_id" ? sort : "name",
    off: Number.isSafeInteger(off) && off > 0 ? off : 0,
  };
}

function toQuery(value: Applied): string {
  const out = new URLSearchParams();
  for (const key of KEYS) {
    const text = value[key];
    if (text && !(key === "sort" && text === "name")) out.set(key, text);
  }
  if (value.off > 0) out.set("off", String(value.off));
  return out.toString();
}

const asId = (text: string) => (text ? Number(text) : "");

/** Names for the classes, sections and streams a page of students refers to. */
function usePlacementNames(orgId: number, schoolId: number, enabled: boolean, years: AcademicYear[], yearIds: number[]) {
  const configIds = [
    ...new Set(
      years
        .filter((y) => yearIds.includes(y.id) && y.academic_config_id !== null)
        .map((y) => y.academic_config_id as number),
    ),
  ].sort((a, b) => a - b);
  const names = useResource(async () => {
    const maps = { classes: new Map<number, string>(), sections: new Map<number, string>(), streams: new Map<number, string>() };
    if (!enabled) return { ok: true as const, data: maps };
    const loaded = await Promise.all(configIds.map((id) => getConfig(orgId, schoolId, id)));
    for (const result of loaded) {
      if (!result.ok) continue;
      for (const c of result.data.classes) maps.classes.set(c.id, c.name);
      for (const s of result.data.sections) maps.sections.set(s.id, s.name);
      for (const s of result.data.streams) maps.streams.set(s.id, s.name);
    }
    return { ok: true as const, data: maps };
  }, `student-placement-${orgId}-${schoolId}-${enabled}-${configIds.join(",")}`);
  return names.resource.state === "ready" ? names.resource.data : null;
}

export function StudentList() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const applied = readParams(search);
  const [draft, setDraft] = useState<Applied>(applied);

  const canView = can(PERM.view);
  const canManage = can(PERM.manage);
  const canNumbers = can(PERM.identifierView);
  const canAcademic = can(PERM.academicSearch) && can("academic.view");
  const canCampuses = can(PERM.academicSearch) && can("campus.view");

  const years = useResource(
    async () => (canAcademic ? listYears(trust.id, schoolId, 100, 0) : { ok: true as const, data: { items: [] as AcademicYear[], total: 0, limit: 100, offset: 0 } }),
    `student-years-${trust.id}-${schoolId}-${canAcademic}`,
  );
  const yearItems = years.resource.state === "ready" ? years.resource.data.items : [];
  const draftYear = yearItems.find((y) => String(y.id) === draft.ay);
  const config = useResource<ConfigDetail | null>(
    async () =>
      canAcademic && draftYear?.academic_config_id
        ? getConfig(trust.id, schoolId, draftYear.academic_config_id)
        : { ok: true as const, data: null as ConfigDetail | null },
    `student-config-${trust.id}-${schoolId}-${draftYear?.academic_config_id ?? "none"}-${canAcademic}`,
  );
  const configData = config.resource.state === "ready" ? config.resource.data : null;
  const campuses = useResource(
    async () =>
      canCampuses
        ? listSchoolCampuses(trust.id, schoolId, 100, 0)
        : { ok: true as const, data: { items: [], total: 0, limit: 100, offset: 0 } },
    `student-campuses-${trust.id}-${schoolId}-${canCampuses}`,
  );
  const campusItems = campuses.resource.state === "ready" ? campuses.resource.data.items : [];

  const filters: StudentFilters = {
    q: applied.q,
    admission_no: canNumbers ? applied.adm : "",
    gr_no: canNumbers ? applied.gr : "",
    record_status: applied.rs,
    academic_year_id: canAcademic ? asId(applied.ay) : "",
    class_id: canAcademic ? asId(applied.cls) : "",
    section_id: canAcademic ? asId(applied.sec) : "",
    stream_id: canAcademic ? asId(applied.str) : "",
    campus_id: canCampuses ? asId(applied.camp) : "",
    sort: applied.sort,
  };
  const query = toQuery(applied);
  const { resource, retry } = useResource(async () => {
    if (!valid || !canView) {
      return { ok: false as const, kind: "forbidden" as const, message: "Your permissions for this school do not include viewing students." };
    }
    return searchStudents(trust.id, schoolId, filters, LIMIT, applied.off);
  }, `students-${trust.id}-${schoolId}-${canView}-${canNumbers}-${canAcademic}-${canCampuses}-${query}`);

  const placementNames = usePlacementNames(
    trust.id,
    schoolId,
    canAcademic,
    yearItems,
    resource.state === "ready" ? resource.data.items.flatMap((h) => (h.enrollment ? [h.enrollment.academic_year_id] : [])) : [],
  );

  if (!valid || !canView) return <NotPermitted>Your permissions for this school do not include viewing students.</NotPermitted>;

  const go = (next: Applied) => router.replace(`${pathname}${toQuery(next) ? `?${toQuery(next)}` : ""}`, { scroll: false });
  const apply = () => go({ ...draft, off: 0 });
  const reset = () => {
    const empty = readParams(new URLSearchParams());
    setDraft(empty);
    go(empty);
  };
  const yearName = (id: number) => yearItems.find((y) => y.id === id)?.name ?? `Year ${id}`;
  const sections = (configData?.sections ?? []).filter((s) => !draft.cls || String(s.class_id) === draft.cls);

  function placement(hit: StudentHit) {
    const e = hit.enrollment;
    if (!e) return <span className="text-secondary">No enrollment</span>;
    const parts = [
      e.class_id ? (placementNames?.classes.get(e.class_id) ?? `Class ${e.class_id}`) : null,
      e.section_id ? (placementNames?.sections.get(e.section_id) ?? `Section ${e.section_id}`) : null,
      e.stream_id ? (placementNames?.streams.get(e.stream_id) ?? `Stream ${e.stream_id}`) : null,
    ].filter(Boolean);
    return (
      <span>
        {parts.length ? parts.join(" · ") : "Not placed"}
        <span className="block text-xs text-secondary">
          {yearItems.length ? yearName(e.academic_year_id) : `Year ${e.academic_year_id}`} · {e.status.toLowerCase()}
        </span>
      </span>
    );
  }

  return (
    <div className="space-y-4">
      <Section
        title="Students"
        description="Students whose records are held by this school."
        actions={
          <span className="flex flex-wrap gap-2">
            {can("student_report.view") && can(PERM.view) && (
              <Link className={linkClass} href={`${base}/register`}>
                General Register
              </Link>
            )}
            {(can("student_import.view") || can("student_import.upload")) && (
              <Link className={linkClass} href={`${base}/imports`}>
                Imports
              </Link>
            )}
            {(can(PERM.identifierView) || can("numbering.view")) && (
              <Link className={linkClass} href={`${base}/numbering`}>
                Numbering
              </Link>
            )}
            {can(PERM.duplicateReview) && (
              <Link className={linkClass} href={`${base}/duplicates`}>
                Duplicate review
              </Link>
            )}
            {canManage && (
              <Link className="inline-flex min-h-10 items-center rounded-control bg-action px-4 text-sm font-semibold text-on-action" href={`${base}/new`}>
                Register student
              </Link>
            )}
          </span>
        }
      >
        <form
          role="search"
          aria-label="Search students"
          noValidate
          className="space-y-3 rounded-card border border-line bg-surface p-4"
          onSubmit={(event) => {
            event.preventDefault();
            apply();
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <FormField label="Name">
              {(props) => <Input {...props} value={draft.q} maxLength={100} onChange={(e) => setDraft({ ...draft, q: e.target.value })} />}
            </FormField>
            {canNumbers && (
              <FormField label="Admission number">
                {(props) => <Input {...props} value={draft.adm} maxLength={120} onChange={(e) => setDraft({ ...draft, adm: e.target.value })} />}
              </FormField>
            )}
            {canNumbers && (
              <FormField label="GR number">
                {(props) => <Input {...props} value={draft.gr} maxLength={120} onChange={(e) => setDraft({ ...draft, gr: e.target.value })} />}
              </FormField>
            )}
            <FormField label="School status">
              {(props) => (
                <Select {...props} value={draft.rs} onChange={(e) => setDraft({ ...draft, rs: e.target.value as Applied["rs"] })}>
                  <option value="">Any</option>
                  <option value="ACTIVE">Active at this school</option>
                  <option value="ENDED">Ended at this school</option>
                </Select>
              )}
            </FormField>
            {canAcademic && (
              <FormField label="Academic year">
                {(props) => (
                  <Select {...props} value={draft.ay} onChange={(e) => setDraft({ ...draft, ay: e.target.value, cls: "", sec: "", str: "" })}>
                    <option value="">Any</option>
                    {yearItems.map((y) => (
                      <option key={y.id} value={y.id}>
                        {y.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            )}
            {canAcademic && (
              <FormField label="Class" hint={draft.ay ? undefined : "Choose an academic year first."}>
                {(props) => (
                  <Select {...props} disabled={!configData} value={draft.cls} onChange={(e) => setDraft({ ...draft, cls: e.target.value, sec: "" })}>
                    <option value="">Any</option>
                    {(configData?.classes ?? []).map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            )}
            {canAcademic && (
              <FormField label="Section">
                {(props) => (
                  <Select {...props} disabled={!configData} value={draft.sec} onChange={(e) => setDraft({ ...draft, sec: e.target.value })}>
                    <option value="">Any</option>
                    {sections.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            )}
            {canAcademic && (
              <FormField label="Stream">
                {(props) => (
                  <Select {...props} disabled={!configData} value={draft.str} onChange={(e) => setDraft({ ...draft, str: e.target.value })}>
                    <option value="">Any</option>
                    {(configData?.streams ?? []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            )}
            {canCampuses && (
              <FormField label="Campus">
                {(props) => (
                  <Select {...props} value={draft.camp} onChange={(e) => setDraft({ ...draft, camp: e.target.value })}>
                    <option value="">Any</option>
                    {campusItems.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            )}
            <FormField label="Sort by">
              {(props) => (
                <Select {...props} value={draft.sort} onChange={(e) => setDraft({ ...draft, sort: e.target.value as StudentSort })}>
                  <option value="name">Name</option>
                  <option value="student_id">Student ID</option>
                  {canNumbers && <option value="admission_no">Admission number</option>}
                  {canNumbers && <option value="gr_no">GR number</option>}
                </Select>
              )}
            </FormField>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary">
              Search
            </Button>
            <Button onClick={reset}>Clear filters</Button>
          </div>
        </form>
        {!canNumbers && (
          <Notice tone="info">Admission and GR numbers are not shown for your role.</Notice>
        )}

        <ResourceView resource={resource} onRetry={retry} label="Loading students">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No students found">
                {query ? "No student matches these filters. Change or clear them to see more." : "This school has no student records yet."}
              </EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Students"
                  rows={page.items}
                  rowKey={(h) => h.student_id}
                  columns={[
                    {
                      header: "Student",
                      cell: (h) => (
                        <Link className={linkClass} href={`${base}/${h.student_id}`}>
                          {h.full_name}
                        </Link>
                      ),
                    },
                    { header: "Student ID", cell: (h) => h.student_id, nowrap: true },
                    ...(canNumbers
                      ? [
                          { header: "Admission no.", cell: (h: StudentHit) => h.admission_no ?? "—", nowrap: true },
                          { header: "GR no.", cell: (h: StudentHit) => h.gr_no ?? "—", nowrap: true },
                        ]
                      : []),
                    {
                      header: "School status",
                      cell: (h) => (
                        <span className="flex flex-wrap gap-1">
                          <Badge tone={h.record_status === "ACTIVE" ? "green" : "grey"}>
                            {h.record_status === "ACTIVE" ? "Active here" : "Ended here"}
                          </Badge>
                          {h.student_status !== "ACTIVE" && <StatusBadge status={h.student_status} />}
                        </span>
                      ),
                    },
                    ...(canAcademic ? [{ header: "Placement", cell: placement }] : []),
                    {
                      header: "Action",
                      cell: (h) => (
                        <Link className={linkClass} href={`${base}/${h.student_id}`}>
                          Open profile
                        </Link>
                      ),
                    },
                  ]}
                />
                <Pagination offset={applied.off} limit={LIMIT} total={page.total} onChange={(off) => go({ ...applied, off })} />
              </div>
            )
          }
        </ResourceView>
      </Section>
    </div>
  );
}
