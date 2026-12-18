"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { PanelTabs, TabPanel } from "@/design-system";
import { useAccess } from "@/lib/session";

import { useTrust } from "../trusts/trust-shell";
import { AcademicBoards, AcademicTemplates } from "./boards";
import { AcademicCalendar } from "./calendar";
import { Curriculum } from "./curriculum";
import { AcademicDepartments } from "./departments";
import { TeachingMediums } from "./mediums";
import { AcademicProgression } from "./progression";
import { AcademicStructure } from "./structure";
import { SubjectMaster } from "./subjects";
import { AcademicYears } from "./years";

const TABS = [
  { id: "boards" as const, label: "Academic boards" },
  { id: "templates" as const, label: "Academic templates" },
  { id: "structure" as const, label: "Configurations" },
  { id: "departments" as const, label: "Departments" },
  { id: "progression" as const, label: "Progression rules" },
  { id: "mediums" as const, label: "Teaching mediums" },
  { id: "subjects" as const, label: "Subjects" },
  { id: "curriculum" as const, label: "Curriculum" },
  { id: "years" as const, label: "Academic years" },
  { id: "calendar" as const, label: "Academic calendars" },
];

export function AcademicSetup({ schoolId: propSchoolId }: { schoolId?: number } = {}) {
  const params = useParams<{ schoolId?: string }>();
  const schoolId = propSchoolId ?? Number(params.schoolId);
  const { trust } = useTrust();
  // Keyed so that nothing chosen for one School survives a switch to another.
  return <SchoolSetup key={`${trust.id}-${schoolId}`} schoolId={schoolId} />;
}

function SchoolSetup({ schoolId }: { schoolId: number }) {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("boards");
  const [yearId, setYearId] = useState<number | null>(null);
  // The configuration in view, shared by its structure and its progression rules.
  const [configId, setConfigId] = useState<number | null>(null);
  const props = { organizationId: trust.id, schoolId };
  // The server decides every action; these only decide which controls are offered.
  const canManage = can("academic.manage", schoolId);
  const canCalendar = can("academic_calendar.manage", schoolId);

  return (
    <div className="space-y-4">
      <PanelTabs label="Academic setup sections" idPrefix="academic" tabs={TABS} value={tab} onChange={setTab} />
      <TabPanel idPrefix="academic" id={tab}>
        {tab === "boards" && <AcademicBoards {...props} canManage={canManage} />}
        {tab === "templates" && <AcademicTemplates {...props} canManage={canManage} />}
        {tab === "structure" && (
          <AcademicStructure
            {...props}
            canManage={canManage}
            selected={configId}
            onSelect={setConfigId}
            onOpenProgression={() => setTab("progression")}
          />
        )}
        {tab === "progression" && (
          <AcademicProgression
            {...props}
            canManage={can("academic_progression.manage", schoolId)}
            configId={configId}
            onSelectConfig={setConfigId}
            onOpenStructure={() => setTab("structure")}
          />
        )}
        {tab === "mediums" && <TeachingMediums {...props} canManage={canManage} configId={configId} onSelectConfig={setConfigId} />}
        {tab === "subjects" && <SubjectMaster {...props} canManage={canManage} />}
        {tab === "curriculum" && (
          <Curriculum {...props} canManage={canManage} configId={configId} onSelectConfig={setConfigId} onOpenStructure={() => setTab("structure")} />
        )}
        {tab === "departments" && <AcademicDepartments {...props} canManage={canManage} />}
        {tab === "years" && (
          <AcademicYears
            {...props}
            canManage={canCalendar}
            onOpenCalendar={(id) => {
              setYearId(id);
              setTab("calendar");
            }}
          />
        )}
        {tab === "calendar" && <AcademicCalendar {...props} canManage={canCalendar} yearId={yearId} onSelectYear={setYearId} />}
      </TabPanel>
    </div>
  );
}
