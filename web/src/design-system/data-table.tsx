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
