"use client";

import type { ReactNode } from "react";

import { ResourceView } from "@/components/api-states";
import { Button, EmptyState, FormField, Notice, Select } from "@/design-system";
import { getConfig, listConfigs, type ConfigDetail } from "@/lib/api/academics";
import { useResource } from "@/lib/use-resource";

interface Props {
  organizationId: number;
  schoolId: number;
  configId: number | null;
  onSelectConfig: (configId: number) => void;
  onOpenStructure?: () => void;
  children: (configId: number) => ReactNode;
}

/** The configuration that progression rules, mediums and curriculum belong to. */
export function ConfigPicker({ organizationId, schoolId, configId, onSelectConfig, onOpenStructure, children }: Props) {
  const configs = useResource(() => listConfigs(organizationId, schoolId), `config-picker-${organizationId}-${schoolId}`);
  return (
    <ResourceView resource={configs.resource} onRetry={configs.retry} label="Loading configurations">
      {(page) => {
        if (page.items.length === 0) return <EmptyState title="No academic configuration yet">Create one under Configurations first.</EmptyState>;
        const chosen = page.items.find((c) => c.id === configId) ?? page.items.find((c) => c.status === "ACTIVE") ?? page.items[0];
        return (
          <div className="space-y-4">
            <div className="flex flex-wrap items-end gap-2">
              <FormField label="Academic configuration">
                {(p) => (
                  <Select {...p} value={String(chosen.id)} onChange={(e) => onSelectConfig(Number(e.target.value))}>
                    {page.items.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} (version {c.version_number}, {c.status.toLowerCase()})
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
              {onOpenStructure && (
                <Button
                  onClick={() => {
                    onSelectConfig(chosen.id);
                    onOpenStructure();
                  }}
                >
                  View class structure
                </Button>
              )}
            </div>
            <div key={chosen.id}>{children(chosen.id)}</div>
          </div>
        );
      }}
    </ResourceView>
  );
}

/** The classes, streams and sections of one configuration, and whether its curriculum can change. */
export function ConfigScope({
  organizationId,
  schoolId,
  configId,
  canManage,
  children,
}: {
  organizationId: number;
  schoolId: number;
  configId: number;
  canManage: boolean;
  children: (detail: ConfigDetail, editable: boolean, historical: boolean) => ReactNode;
}) {
  const detail = useResource(() => getConfig(organizationId, schoolId, configId), `config-scope-${organizationId}-${schoolId}-${configId}`);
  return (
    <ResourceView resource={detail.resource} onRetry={detail.retry} label="Loading academic structure">
      {(data) => {
        const historical = data.config.status === "ARCHIVED" || data.config.is_locked_for_history;
        return (
          <div className="space-y-4">
            {historical && (
              <Notice tone="warning">
                This configuration is {data.config.status === "ARCHIVED" ? "archived" : "in use by an academic year"}. It is kept as history and is
                read-only; create a new version to change it.
              </Notice>
            )}
            {children(data, canManage && !historical, historical)}
          </div>
        );
      }}
    </ResourceView>
  );
}

/** "Class 11 · Science · Section A", or the whole configuration. */
export function scopeName(
  detail: ConfigDetail,
  t: { level_id?: number | null; class_id?: number | null; stream_id?: number | null; section_id?: number | null },
): string {
  const named = <T extends { id: number; name: string }>(rows: T[], id: number | null | undefined, label: string) =>
    id == null ? null : (rows.find((r) => r.id === id)?.name ?? `${label} #${id}`);
  const section = detail.sections.find((s) => s.id === t.section_id);
  const parts = [
    named(detail.levels, t.level_id, "Level"),
    named(detail.classes, t.class_id ?? section?.class_id, "Class"),
    named(detail.streams, t.stream_id ?? section?.stream_id, "Stream"),
    named(detail.sections, t.section_id, "Section"),
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "Whole configuration";
}
