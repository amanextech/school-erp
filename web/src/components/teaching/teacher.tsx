"use client";

/**
 * The teacher's read-only view (RBAC-014-R2 S3, S4, S6). Each screen shows exactly the fields
 * the server returned; the server decides every class, student and contact on every request.
 */

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { useTrust } from "@/components/trusts/trust-shell";
import {
  BackLink,
  Badge,
  Button,
  Card,
  DataTable,
  DetailList,
  EmptyState,
  FormField,
  Notice,
  PanelTabs,
  Section,
  Select,
  TabPanel,
  linkClass,
} from "@/design-system";
import {
  getHistoryStudent,
  getMyStudent,
  listHistoryStudents,
  listHistoryTeachers,
  listHistoryYears,
  listMyClasses,
  listMyStudentGuardians,
  listMyStudents,
  type MyClass,
  type TeacherRef,
} from "@/lib/api/teaching";
import { formatDate } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { responsibilityLabel } from "./shared";

const PAGE = 50;

function useSchool() {
  const { trust } = useTrust();
  const params = useParams<{ schoolId: string; studentId?: string }>();
  return { org: trust.id, school: Number(params.schoolId), student: Number(params.studentId) };
}

const classTitle = (c: { class_name: string | null; class_id: number; section_name: string | null; section_id: number | null }) =>
  `${c.class_name ?? `Class #${c.class_id}`}${c.section_id ? ` · ${c.section_name ?? `Section #${c.section_id}`}` : ""}`;

function Teachers({ teachers, historical = false }: { teachers: TeacherRef[]; historical?: boolean }) {
  if (teachers.length === 0) return <p className="text-sm text-secondary">No teachers recorded.</p>;
  return (
    <ul className="space-y-1 text-sm">
      {teachers.map((t, index) => (
        <li key={index} className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-heading">{t.teacher_name}</span>
          <span>
            {responsibilityLabel(t.responsibility)}
            {t.subject_name ? ` · ${t.subject_name}` : ""}
          </span>
          {t.left_school && <Badge tone="grey">Left School</Badge>}
          {!historical && (t.work_email || t.work_phone) && (
            <span className="text-secondary">{[t.work_email, t.work_phone].filter(Boolean).join(" · ")}</span>
          )}
        </li>
      ))}
    </ul>
  );
}

export function MyTeaching() {
  const [tab, setTab] = useState<"current" | "history">("current");
  return (
    <Section title="My teaching" description="Read-only records for the classes you teach, and earlier academic years.">
      <PanelTabs
        label="Teaching records"
        idPrefix="teaching"
        tabs={[
          { id: "current", label: "Current classes" },
          { id: "history", label: "Previous years" },
        ]}
        value={tab}
        onChange={setTab}
      />
      <TabPanel idPrefix="teaching" id={tab}>
        {tab === "current" ? <CurrentClasses /> : <History />}
      </TabPanel>
    </Section>
  );
}

function CurrentClasses() {
  const { org, school } = useSchool();
  const [chosen, setChosen] = useState<MyClass | null>(null);
  const classes = useResource(() => listMyClasses(org, school), `my-classes-${org}-${school}`);
  return (
    <ResourceView resource={classes.resource} onRetry={classes.retry} label="Loading your classes">
      {({ items }) =>
        items.length === 0 ? (
          <EmptyState title="No current classes">You have no current teaching assignment at this School.</EmptyState>
        ) : (
          <div className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2">
              {items.map((c) => (
                <Card key={`${c.class_id}-${c.section_id}`}>
                  <h3 className="font-semibold text-heading">{classTitle(c)}</h3>
                  <p className="mb-2 text-xs text-secondary">
                    You: {c.my_responsibilities.map(responsibilityLabel).join(", ") || "Additional viewing"}
                  </p>
                  <Teachers teachers={c.teachers} />
                  <Button className="mt-3" aria-pressed={chosen === c} onClick={() => setChosen(c)}>
                    View students of {classTitle(c)}
                  </Button>
                </Card>
              ))}
            </div>
            {chosen && <Roster key={`${chosen.class_id}-${chosen.section_id}`} klass={chosen} />}
          </div>
        )
      }
    </ResourceView>
  );
}

function Pager({ offset, total, onChange }: { offset: number; total: number; onChange: (offset: number) => void }) {
  if (total <= PAGE) return null;
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm">
      <Button disabled={offset === 0} onClick={() => onChange(offset - PAGE)}>
        Previous
      </Button>
      <span>
        {offset + 1}–{Math.min(offset + PAGE, total)} of {total}
      </span>
      <Button disabled={offset + PAGE >= total} onClick={() => onChange(offset + PAGE)}>
        Next
      </Button>
    </p>
  );
}

function Roster({ klass }: { klass: MyClass }) {
  const { org, school } = useSchool();
  const [offset, setOffset] = useState(0);
  const students = useResource(
    () =>
      listMyStudents(org, school, {
        classId: klass.class_id,
        sectionId: klass.section_id ?? undefined,
        limit: PAGE,
        offset,
      }),
    `my-students-${org}-${school}-${klass.class_id}-${klass.section_id}-${offset}`,
  );
  return (
    <ResourceView resource={students.resource} onRetry={students.retry} label="Loading students">
      {({ items, total }) =>
        items.length === 0 ? (
          <EmptyState title="No students in this class" />
        ) : (
          <div className="space-y-2">
            <DataTable
              label={`Students of ${classTitle(klass)}`}
              rows={items}
              rowKey={(row) => row.student_id}
              columns={[
                {
                  header: "Student",
                  cell: (row) => (
                    <Link className={linkClass} href={`/trusts/${org}/schools/${school}/my-classes/${row.student_id}`}>
                      {row.full_name ?? `Student #${row.student_id}`}
                    </Link>
                  ),
                },
              ]}
            />
            <Pager offset={offset} total={total} onChange={setOffset} />
          </div>
        )
      }
    </ResourceView>
  );
}

const CONTACT_STATUS = {
  RESTRICTED: "Contact restricted",
  NOT_ENABLED: "Contacts not yet enabled by the School",
  NOT_PERMITTED: "Contacts not available to you",
  AVAILABLE: "",
} as const;

export function MyStudentProfile() {
  const { org, school, student } = useSchool();
  const profile = useResource(() => getMyStudent(org, school, student), `my-student-${org}-${school}-${student}`);
  return (
    <div className="space-y-4">
      <BackLink href={`/trusts/${org}/schools/${school}/my-classes`}>My teaching</BackLink>
      <ResourceView resource={profile.resource} onRetry={profile.retry} label="Loading student">
        {(s) => (
          <>
            <Section title={s.full_name} description={classTitle(s)}>
              <Card>
                <DetailList
                  items={[
                    ["Preferred name", s.preferred_name ?? "—"],
                    ["Date of birth", formatDate(s.date_of_birth)],
                    ["Gender", s.gender ?? "—"],
                    ["Admission number", s.admission_no ?? "—"],
                    ["Subjects", s.subjects.map((x) => x.name ?? `Subject #${x.subject_id}`).join(", ") || "—"],
                  ]}
                />
              </Card>
            </Section>
            <Section title="Teachers">
              <Teachers teachers={s.teachers} />
            </Section>
            <Guardians />
          </>
        )}
      </ResourceView>
    </div>
  );
}

function Guardians() {
  const { org, school, student } = useSchool();
  const guardians = useResource(
    () => listMyStudentGuardians(org, school, student),
    `my-guardians-${org}-${school}-${student}`,
  );
  return (
    <Section title="Parents and guardians">
      <ResourceView resource={guardians.resource} onRetry={guardians.retry} label="Loading guardians">
        {({ items }) =>
          items.length === 0 ? (
            <EmptyState title="No guardians recorded" />
          ) : (
            <ul className="space-y-2">
              {items.map((g, index) => (
                <li key={index} className="rounded-card border border-line bg-surface p-3 text-sm [overflow-wrap:anywhere]">
                  <span className="font-medium text-heading">{g.name}</span>{" "}
                  <span className="text-secondary">{g.relationship_type.toLowerCase().replaceAll("_", " ")}</span>
                  <p>
                    {g.contact_status === "AVAILABLE" ? (
                      [g.mobile_number, g.email].filter(Boolean).join(" · ") || "No contact details"
                    ) : (
                      <Badge tone="amber">{CONTACT_STATUS[g.contact_status]}</Badge>
                    )}
                  </p>
                </li>
              ))}
            </ul>
          )
        }
      </ResourceView>
    </Section>
  );
}

function History() {
  const { org, school } = useSchool();
  const [yearId, setYearId] = useState("");
  const years = useResource(() => listHistoryYears(org, school), `history-years-${org}-${school}`);
  return (
    <ResourceView resource={years.resource} onRetry={years.retry} label="Loading previous years">
      {({ items }) =>
        items.length === 0 ? (
          <EmptyState title="No previous academic years" />
        ) : (
          <div className="space-y-4">
            <div className="max-w-sm">
              <FormField label="Previous academic year">
                {(props) => (
                  <Select {...props} value={yearId} onChange={(e) => setYearId(e.target.value)}>
                    <option value="">Choose a year</option>
                    {items.map((y) => (
                      <option key={y.academic_year_id} value={y.academic_year_id}>
                        {y.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            </div>
            <Notice>Historical records are read-only and hold academic information only.</Notice>
            {yearId && <Year key={yearId} yearId={Number(yearId)} />}
          </div>
        )
      }
    </ResourceView>
  );
}

function Year({ yearId }: { yearId: number }) {
  const { org, school } = useSchool();
  const [offset, setOffset] = useState(0);
  const [student, setStudent] = useState<number | null>(null);
  const students = useResource(
    () => listHistoryStudents(org, school, yearId, PAGE, offset),
    `history-students-${org}-${school}-${yearId}-${offset}`,
  );
  const teachers = useResource(
    () => listHistoryTeachers(org, school, yearId),
    `history-teachers-${org}-${school}-${yearId}`,
  );
  return (
    <div className="space-y-4">
      <ResourceView resource={students.resource} onRetry={students.retry} label="Loading students">
        {({ items, total }) =>
          items.length === 0 ? (
            <EmptyState title="No students recorded for this year" />
          ) : (
            <div className="space-y-2">
              <DataTable
                label="Students of the year"
                rows={items}
                rowKey={(row) => row.student_id}
                columns={[
                  { header: "Student", cell: (row) => row.full_name ?? `Student #${row.student_id}` },
                  {
                    header: "Record",
                    cell: (row) => (
                      <Button aria-label={`View record of ${row.full_name}`} onClick={() => setStudent(row.student_id)}>
                        View record
                      </Button>
                    ),
                  },
                ]}
              />
              <Pager offset={offset} total={total} onChange={setOffset} />
            </div>
          )
        }
      </ResourceView>
      {student !== null && <YearRecord key={student} yearId={yearId} student={student} />}
      <Section title="Teachers of that year">
        <ResourceView resource={teachers.resource} onRetry={teachers.retry} label="Loading teachers">
          {({ items }) => <Teachers teachers={items} historical />}
        </ResourceView>
      </Section>
    </div>
  );
}

function YearRecord({ yearId, student }: { yearId: number; student: number }) {
  const { org, school } = useSchool();
  const record = useResource(
    () => getHistoryStudent(org, school, yearId, student),
    `history-student-${org}-${school}-${yearId}-${student}`,
  );
  return (
    <ResourceView resource={record.resource} onRetry={record.retry} label="Loading record">
      {(r) => (
        <Card>
          <h3 className="font-semibold text-heading">{r.full_name ?? `Student #${r.student_id}`}</h3>
          <ul className="my-2 text-sm">
            {r.placements.map((p, index) => (
              <li key={index}>
                {classTitle(p)}: {formatDate(p.from_date)} – {p.to_date ? formatDate(p.to_date) : "end of year"}
              </li>
            ))}
          </ul>
          <p className="mb-2 text-sm">
            Subjects: {r.subjects.map((s) => s.name ?? `Subject #${s.subject_id}`).join(", ") || "—"}
          </p>
          <Teachers teachers={r.teachers} historical />
        </Card>
      )}
    </ResourceView>
  );
}
