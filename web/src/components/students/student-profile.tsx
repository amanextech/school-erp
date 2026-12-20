"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import {
  Badge,
  DetailList,
  LinkButton,
  Notice,
  PanelTabs,
  Section,
  StatCard,
  StatusBadge,
  TabPanel,
  linkClass,
} from "@/design-system";
import {
  getStudent,
  listDocuments,
  listEmergencyContacts,
  listGuardians,
  type EmergencyContact,
  type Guardian,
  type Student,
  type StudentDocument,
} from "@/lib/api/students";
import { listIdentifiers, type StudentIdentifier } from "@/lib/api/student-registers";
import { formatDate } from "@/lib/format";
import { useResource, type Resource } from "@/lib/use-resource";

import { NotPermitted, PERM, useStudentScope } from "./common";
import { EmergencyContacts } from "./emergency-contacts";
import { Guardians } from "./guardians";
import { IdentitySection } from "./identity-section";
import { PersonalDetails } from "./personal-details";
import { StudentDocuments } from "./student-documents";
import { StudentNumbers } from "./student-numbers";

type TabId = "overview" | "details" | "guardians" | "contacts" | "documents" | "numbers" | "identity";

export interface SectionProps {
  student: Student;
  reload: () => Promise<void>;
}

export function StudentProfile() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const params = useParams<{ studentId?: string }>();
  const created = useSearchParams().get("created") === "1";
  const studentId = Number(params.studentId);
  const idValid = Number.isSafeInteger(studentId) && studentId > 0;
  const canView = can(PERM.view);
  const [tab, setTab] = useState<TabId>("overview");

  const { resource, reload, retry } = useResource(async () => {
    if (!valid || !idValid || !canView) {
      return { ok: false as const, kind: "forbidden" as const, message: "Your permissions for this school do not include viewing students." };
    }
    return getStudent(trust.id, schoolId, studentId);
  }, `student-${trust.id}-${schoolId}-${studentId}-${canView}`);

  if (!valid || !idValid) return <NotPermitted>This address is not valid.</NotPermitted>;
  if (!canView) return <NotPermitted>Your permissions for this school do not include viewing students.</NotPermitted>;

  const tabs: { id: TabId; label: string }[] = [
    { id: "overview", label: "Overview" },
    { id: "details", label: "Personal details" },
    ...(can(PERM.relationshipView)
      ? [
          { id: "guardians" as const, label: "Guardians" },
          { id: "contacts" as const, label: "Emergency contacts" },
        ]
      : []),
    ...(can(PERM.documentView) ? [{ id: "documents" as const, label: "Documents" }] : []),
    ...(can(PERM.identifierView) ? [{ id: "numbers" as const, label: "Numbers and register" }] : []),
    { id: "identity", label: "Identity and corrections" },
  ];
  const current = tabs.some((t) => t.id === tab) ? tab : "overview";

  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb">
        <Link className={linkClass} href={base}>
          ← Back to students
        </Link>
      </nav>
      <ResourceView resource={resource} onRetry={retry} label="Loading student">
        {(student) => (
          <div className="space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold text-heading">{student.identity.full_name}</h2>
                <p className="mt-1 text-sm text-secondary">Student ID {student.id}</p>
              </div>
              <span className="flex flex-wrap gap-2">
                <Badge tone={student.record_status === "ACTIVE" ? "green" : "grey"}>
                  {student.record_status === "ACTIVE" ? "Active at this school" : "Ended at this school"}
                </Badge>
                {student.status !== "ACTIVE" && <StatusBadge status={student.status} />}
              </span>
            </div>
            {created && <Notice tone="success">Student created. Their permanent Student ID is {student.id}.</Notice>}
            {student.record_status !== "ACTIVE" && (
              <Notice tone="info">
                This student’s record at this school has ended. History stays readable; changes are refused.
              </Notice>
            )}
            <PanelTabs label="Student sections" idPrefix="student" tabs={tabs} value={current} onChange={setTab} />
            <TabPanel idPrefix="student" id={current}>
              {current === "overview" && <Overview student={student} onOpen={setTab} />}
              {current === "details" && <PersonalDetails student={student} reload={reload} />}
              {current === "guardians" && <Guardians student={student} reload={reload} />}
              {current === "contacts" && <EmergencyContacts student={student} reload={reload} />}
              {current === "documents" && <StudentDocuments student={student} reload={reload} />}
              {current === "numbers" && <StudentNumbers student={student} reload={reload} />}
              {current === "identity" && <IdentitySection student={student} reload={reload} />}
            </TabPanel>
          </div>
        )}
      </ResourceView>
    </div>
  );
}

function countOf<T>(resource: Resource<{ items: T[] }>, allowed: boolean, pick: (item: T) => boolean): string {
  if (!allowed) return "Not shown";
  if (resource.state === "loading") return "…";
  if (resource.state === "failed") return "Unavailable";
  return String(resource.data.items.filter(pick).length);
}

function Overview({ student, onOpen }: { student: Student; onOpen: (tab: TabId) => void }) {
  const { trust, schoolId, can } = useStudentScope();
  const canRel = can(PERM.relationshipView);
  const canDocs = can(PERM.documentView);
  const key = `${trust.id}-${schoolId}-${student.id}`;
  const guardians = useResource(
    async () => (canRel ? listGuardians(trust.id, schoolId, student.id) : { ok: true as const, data: { items: [] as Guardian[] } }),
    `overview-guardians-${key}-${canRel}`,
  );
  const contacts = useResource(
    async () => (canRel ? listEmergencyContacts(trust.id, schoolId, student.id) : { ok: true as const, data: { items: [] as EmergencyContact[] } }),
    `overview-contacts-${key}-${canRel}`,
  );
  const documents = useResource(
    async () => (canDocs ? listDocuments(trust.id, schoolId, student.id) : { ok: true as const, data: { items: [] as StudentDocument[] } }),
    `overview-documents-${key}-${canDocs}`,
  );
  const canNumbers = can(PERM.identifierView);
  const numbers = useResource(
    async () => (canNumbers ? listIdentifiers(trust.id, schoolId, student.id, false) : { ok: true as const, data: { items: [] as StudentIdentifier[] } }),
    `overview-numbers-${key}-${canNumbers}`,
  );
  const heldNumber = (registry: string) => {
    if (!canNumbers) return "Not shown";
    if (numbers.resource.state === "loading") return "…";
    if (numbers.resource.state === "failed") return "Unavailable";
    return numbers.resource.data.items.find((i) => i.registry === registry && i.status === "CURRENT")?.value ?? "Not issued";
  };
  const identity = student.identity;
  const failed = [guardians, contacts, documents].some((r) => r.resource.state === "failed");

  return (
    <div className="space-y-5">
      <Section title="Identity">
        <DetailList
          items={[
            ["Permanent Student ID", String(student.id)],
            ["Full name", identity.full_name],
            ["Given name", identity.given_name ?? ""],
            ["Family name", identity.family_name ?? ""],
            ["Preferred name", identity.preferred_name ?? ""],
            ["Date of birth", identity.date_of_birth ? formatDate(identity.date_of_birth) : ""],
            ["Admission number", heldNumber("ADMISSION_NO")],
            ["GR number", heldNumber("GR_NO")],
            ["Identity version", String(identity.version_number)],
            ["School record", student.record_status === "ACTIVE" ? "Active" : "Ended"],
          ]}
        />
      </Section>
      <Section title="Summary" description="Open a section to see or change the details.">
        <div className="grid gap-3 sm:grid-cols-3">
          <StatCard label="Current guardians" value={countOf(guardians.resource, canRel, (g) => g.is_current && g.status === "ACTIVE")} />
          <StatCard label="Current emergency contacts" value={countOf(contacts.resource, canRel, (c) => c.is_current && c.status === "ACTIVE")} />
          <StatCard label="Active documents" value={countOf(documents.resource, canDocs, (d) => d.status === "ACTIVE")} />
        </div>
        {failed && (
          <Notice tone="warning">
            Some counts could not be loaded. Open the section to try again.
          </Notice>
        )}
        <p className="flex flex-wrap gap-3 text-sm">
          {canRel && <LinkButton onClick={() => onOpen("guardians")}>Guardians</LinkButton>}
          {canRel && <LinkButton onClick={() => onOpen("contacts")}>Emergency contacts</LinkButton>}
          {canDocs && <LinkButton onClick={() => onOpen("documents")}>Documents</LinkButton>}
          {canNumbers && <LinkButton onClick={() => onOpen("numbers")}>Numbers and register</LinkButton>}
        </p>
      </Section>
    </div>
  );
}
