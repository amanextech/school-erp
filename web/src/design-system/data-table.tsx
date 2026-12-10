import type { ReactNode } from "react";

export type Column<T> = {
  header: string;
  cell: (row: T) => ReactNode;
  /** For the actions column. Never wraps. */
  align?: "right";
  /** Keep short values such as dates on one line. */
  nowrap?: boolean;
};

/** A table on wider screens; one labelled card per row on phones. */
export function DataTable<T>({
  label,
  rows,
  rowKey,
  columns,
}: {
  label: string;
  rows: T[];
  rowKey: (row: T) => number | string;
  columns: Column<T>[];
}) {
  return (
    <div className="on-surface overflow-x-auto md:rounded-card md:border md:border-line md:bg-surface md:shadow-soft">
      <table aria-label={label} className="block w-full text-sm md:table">
        <thead className="sr-only md:not-sr-only md:table-header-group">
          <tr className="md:border-b md:border-line md:bg-surface-muted">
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
        <tbody className="block space-y-2 md:table-row-group md:space-y-0">
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              className="block rounded-card border border-line bg-surface p-3 shadow-soft md:table-row md:rounded-none md:border-0 md:border-b md:border-line md:p-0 md:shadow-none md:last:border-0 md:hover:bg-surface-muted"
            >
              {columns.map((column) => (
                <td
                  key={column.header}
                  className={`flex items-center justify-between gap-3 py-1 md:table-cell md:px-4 md:py-2.5 md:align-middle ${
                    column.align === "right" ? "md:whitespace-nowrap md:text-right" : ""
                  } ${column.nowrap ? "md:whitespace-nowrap" : ""}`}
                >
                  <span aria-hidden="true" className="text-xs text-secondary md:hidden">
                    {column.header}
                  </span>
                  <span
                    className={`min-w-0 break-words text-right md:block ${
                      // A text button's padding is pulled out so it lines up with the header.
                      column.align === "right" ? "md:[&>button]:-mr-4" : "md:text-left"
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
