"use client";

import { useRef, type KeyboardEvent, type ReactNode } from "react";

export interface TabItem<Id extends string = string> {
  id: Id;
  label: ReactNode;
}

/**
 * A controlled, accessible tab strip for in-page panels (route tabs use `Tabs`) (WAI-ARIA tabs, automatic activation).
 *
 * Arrow Left/Right move to the previous/next tab and wrap, Home/End jump to the ends; the
 * selected tab is the only one in the tab order. Element ids are `${idPrefix}-tab-${id}` and
 * the panel (see `TabPanel`) is `${idPrefix}-panel-${id}`, so tests and links can target them.
 * Two columns on a phone, one wrapping row from `sm` up.
 */
export function PanelTabs<Id extends string>({
  label,
  idPrefix,
  tabs,
  value,
  onChange,
}: {
  label: string;
  idPrefix: string;
  tabs: ReadonlyArray<TabItem<Id>>;
  value: Id;
  onChange: (id: Id) => void;
}) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  function onKeyDown(event: KeyboardEvent, index: number) {
    const last = tabs.length - 1;
    const target =
      event.key === "ArrowRight" ? (index + 1) % tabs.length
      : event.key === "ArrowLeft" ? (index + last) % tabs.length
      : event.key === "Home" ? 0
      : event.key === "End" ? last
      : null;
    if (target === null) return;
    event.preventDefault();
    onChange(tabs[target].id);
    refs.current[target]?.focus();
  }

  return (
    <div role="tablist" aria-label={label} className="flex gap-x-1 overflow-x-auto border-b border-line sm:flex-wrap sm:overflow-x-visible">
      {tabs.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(node) => {
              refs.current[index] = node;
            }}
            id={`${idPrefix}-tab-${item.id}`}
            role="tab"
            type="button"
            aria-selected={selected}
            aria-controls={`${idPrefix}-panel-${item.id}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => onKeyDown(event, index)}
            className={`border-b-2 px-3 py-2.5 text-left text-sm font-medium focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-indicator shrink-0 whitespace-nowrap ${
              selected ? "border-indicator text-heading" : "border-transparent text-secondary hover:text-heading"
            }`}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}

/** The panel for the selected tab. */
export function TabPanel({ idPrefix, id, children }: { idPrefix: string; id: string; children: ReactNode }) {
  return (
    <div role="tabpanel" id={`${idPrefix}-panel-${id}`} aria-labelledby={`${idPrefix}-tab-${id}`}>
      {children}
    </div>
  );
}
