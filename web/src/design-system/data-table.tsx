import type { ReactNode } from "react";

export type Column<T> = {
  header: string;
  cell: (row: T) => ReactNode;
  /** For the actions column. Never wraps. */
  align?: "right";
  /** Keep short values such as dates on one line. */
  nowrap?: boolean;
  /** In card layout, put the value under its label and use the full width. */
  stack?: boolean;
};

// Whole class names, so the styles for both breakpoints are generated.
const LAYOUT = {
  md: {
    frame: "md:rounded-card md:border md:border-line md:bg-surface md:shadow-soft",
    table: "md:table",
    head: "md:not-sr-only md:table-header-group",
    headRow: "md:border-b md:border-line md:bg-surface-muted",
    body: "md:table-row-group md:space-y-0",
    row: "md:table-row md:rounded-none md:border-0 md:border-b md:border-line md:p-0 md:shadow-none md:last:border-0 md:hover:bg-surface-muted",
    cell: "md:table-cell md:px-4 md:py-2.5 md:align-middle",
    alignRight: "md:whitespace-nowrap md:text-right",
    noWrap: "md:whitespace-nowrap",
    label: "md:hidden",
    value: "md:block",
    valueRight: "md:[&>button]:-mr-4",
    valueLeft: "md:text-left",
  },
  xl: {
    frame: "xl:rounded-card xl:border xl:border-line xl:bg-surface xl:shadow-soft",
    table: "xl:table",
    head: "xl:not-sr-only xl:table-header-group",
    headRow: "xl:border-b xl:border-line xl:bg-surface-muted",
    body: "xl:table-row-group xl:space-y-0",
    row: "xl:table-row xl:rounded-none xl:border-0 xl:border-b xl:border-line xl:p-0 xl:shadow-none xl:last:border-0 xl:hover:bg-surface-muted",
    cell: "xl:table-cell xl:px-4 xl:py-2.5 xl:align-middle",
    alignRight: "xl:whitespace-nowrap xl:text-right",
    noWrap: "xl:whitespace-nowrap",
    label: "xl:hidden",
    value: "xl:block",
    valueRight: "xl:[&>button]:-mr-4",
    valueLeft: "xl:text-left",
  },
};

/** A table on wider screens; one labelled card per row on narrower ones. */
export function DataTable<T>({
  label,
  rows,
  rowKey,
  columns,
  cardsBelow = "md",
}: {
  label: string;
  rows: T[];
  rowKey: (row: T) => number | string;
  columns: Column<T>[];
  /** Keep cards up to this width: "xl" suits a table too wide to sit beside the menu on a tablet. */
  cardsBelow?: keyof typeof LAYOUT;
}) {
  const at = LAYOUT[cardsBelow];
  return (
    <div className={`on-surface overflow-x-auto ${at.frame}`}>
      <table aria-label={label} className={`block w-full text-sm ${at.table}`}>
        <thead className={`sr-only ${at.head}`}>
          <tr className={at.headRow}>
            {columns.map((column) => (
              <th
                key={column.header}
                scope="col"
                className={`px-4 py-2.5 text-xs font-semibold uppercase tracking-wide text-secondary ${column.align === "right" ? "text-right" : "text-left"}`}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className={`block space-y-2 ${at.body}`}>
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              className={`block rounded-card border border-line bg-surface p-3 shadow-soft ${at.row}`}
            >
              {columns.map((column) => (
                <td
                  key={column.header}
                  className={`flex gap-3 py-1 ${
                    column.stack ? "flex-col gap-1" : "items-center justify-between"
                  } ${at.cell} ${
                    column.align === "right" ? at.alignRight : ""
                  } ${column.nowrap ? at.noWrap : ""}`}
                >
                  <span aria-hidden="true" className={`text-xs text-secondary ${at.label}`}>
                    {column.header}
                  </span>
                  <span
                    className={`min-w-0 break-words ${column.stack ? "" : "text-right"} ${at.value} ${
                      // A text button's padding is pulled out so it lines up with the header.
                      column.align === "right" ? at.valueRight : at.valueLeft
                    }`}
                  >
                    {column.cell(row)}
                  </span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Previous / Next for a paged list, with "Showing 1-50 of 120". */
export function Pagination({
  offset,
  limit,
  total,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit) return null;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + limit, total);
  const step = "min-h-10 rounded-control border border-line bg-surface px-3 text-sm font-medium text-heading hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-50";
  return (
    <nav aria-label="Pages" className="flex flex-wrap items-center justify-between gap-2 text-sm text-secondary">
      <span>
        Showing {first}–{last} of {total}
      </span>
      <span className="flex gap-2">
        <button type="button" className={step} disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </button>
        <button type="button" className={step} disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
          Next
        </button>
      </span>
    </nav>
  );
}
