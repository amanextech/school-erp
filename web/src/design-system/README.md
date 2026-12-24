# School ERP design system

One set of tokens and components for every module. Style: **Soft Velvet Matte**.

## Themes

A theme is a set of values for the same semantic names, defined in `themes.css`
and applied with `data-theme` (the `theme` prop of `AppShell`). Components are never
copied per theme.

| | Theme A, `sky-ocean` (default) | Theme B, `raven-teal` (under review) |
|---|---|---|
| Main, about 60% | Sky `#EAF4FB` | Raven Teal `#16292B` |
| Secondary, about 30% | Ocean `#0B4A6F` | Seagrass Grey `#9FB3AB` |
| Accent, about 10% | Coral `#FF6B5A` | Apricot Flare `#FF8A1F` |
| Cards, tables, forms | `#FCFEFF` | light Seagrass `#E9EFEC` |
| Primary button | Ocean, white text | Apricot, Raven Teal text |
| Application bar | Ocean | Seagrass Grey |

Theme B is used only by `/design-preview/raven-teal`. Applying it anywhere else needs
Product Owner approval. There is no theme switcher.

## Soft Velvet Matte rules

- Flat, muted surfaces. No gradients, glass, blur, shine or neon.
- Two shadows only: `shadow-soft` (cards) and `shadow-lifted` (dialogs).
- Thin `border-line` borders; `rounded-control` for controls, `rounded-card` for panels.
- Calm type: the Geist family, semibold headings, no all-caps except table headers
  and group labels.
- Hover changes a background or underline, nothing moves. Reduced motion is honoured.
- Text meets WCAG AA (4.5:1); control outlines and focus rings meet 3:1. The tests
  check both themes.

## Components

Import from `@/design-system` only.

| Component | Use |
|---|---|
| `AppShell`, `MainNavigation`, `NavButton` | Page frame and application bar |
| `PageHeader` | The page's one `h1`, with description, badge and actions |
| `Section` | A titled block (`h2`) with actions |
| `Card`, `CardLink`, `Panel`, `StatCard`, `Disclosure` | Surfaces |
| `DetailList` | Labelled values of one record |
| `Tabs`, `BackLink` | Movement within a record (route links) |
| `PanelTabs`, `TabPanel` | Switching panels on one page: controlled, arrow/Home/End keys, `${idPrefix}-tab-${id}` / `-panel-` ids |
| `Button`, `buttonClass`, `linkClass`, `LinkButton` | Actions and links (`LinkButton`: an in-text action styled as a link) |
| `FormField`, `Input`, `Select`, `Textarea`, `Checkbox`, `FieldGroup`, `FieldError` | Forms |
| `PasswordField` | Password box with Show / Hide inside its border, full field width (added for authentication) |
| `InputWithAction`, `InputAction` | An input with one small action (Show, Change) inside its border, so it keeps the width of every other field |
| `SegmentedControl` | Exclusive choices that switch the form below (no longer used by sign-in or registration, which use one form) |
| `DataTable`, `Pagination` | Table on wide screens, labelled cards on phones; Previous / Next (`Pagination` added for Trust lists) |
| `Dialog`, `FormDialog`, `ConfirmationDialog` | Modal work, one size |
| `Badge`, `StatusBadge` | Record state |
| `Notice`, `LoadingState`, `EmptyState`, `ErrorState` | Feedback |

### Variants

- `Button` / `buttonClass`: `primary`, `accent` (the one action to notice),
  `secondary` (default), `danger`, `subtle` (quiet destructive, for table rows).
- `Badge tone`: `green`, `grey`, `amber`, `red`, `blue`.
- `Notice tone`: `info`, `success`, `warning`, `error`.
- `DataTable` column: `align: "right"` for actions, `nowrap` for dates and short values.
- `DataTable` `cardsBelow="xl"`: keep cards up to 1280 px for a table too wide to sit beside the menu on a tablet (approval rules).

## What does not belong here

No API calls, sessions, permissions or Trust, School or Admissions rules. Wiring to
API results lives in `src/components/api-states.tsx` (`ResourceView`, `FailureState`,
`useAction`, `ActionError`, `ConfirmDialog`). Screens use `ConfirmDialog` from there
for anything that calls the server.

## Reusing it in a new module

Put routes under `src/app/<module>/` and screens under `src/components/<module>/`. The
layout always renders its page segment, and each page puts its own `SessionGate` around
its screen (AUTH-ROUTING-001-R2, as `/dashboard` does). A layout that swaps `{children}`
for a loading or sign-in state drops the page from rendering, which Next.js reports as
the "could not validate that a segment in your UI has instant navigation" insight:

```tsx
// layout.tsx
<AppShell>{children}</AppShell>   {/* from @/components/app-shell: session and navigation */}

// page.tsx
<SessionGate><MyScreen /></SessionGate>
```

A signed-out visitor is sent to one of the two sign-in entry points (`/` institutional,
`/platform` Platform Administration; see `src/lib/entry.ts`). Never add another sign-in page.

A new page:

```tsx
"use client";

import { ResourceView } from "@/components/api-states";
import { DataTable, PageHeader, StatusBadge } from "@/design-system";
import { listSchools } from "@/lib/api/schools"; // your module's API file
import { useResource } from "@/lib/use-resource";

export function SchoolList() {
  const { resource, retry } = useResource(listSchools, "schools");
  return (
    <div className="space-y-4">
      <PageHeader title="Schools" />
      <ResourceView resource={resource} onRetry={retry}>
        {(schools) => (
          <DataTable
            label="Schools"
            rows={schools}
            rowKey={(school) => school.id}
            columns={[
              { header: "Name", cell: (school) => school.name },
              { header: "Status", cell: (school) => <StatusBadge status={school.status} /> },
            ]}
          />
        )}
      </ResourceView>
    </div>
  );
}
```

Page files may use Tailwind for layout and spacing. Colour, shadow, border colour and
control styling come from components and tokens.

## Adding a token or component

1. Colour or depth: add `--ds-<name>` to **both** theme blocks in `themes.css` (and
   the Raven Teal `.on-surface` block if it is text that appears both on the page and
   on cards), then publish it once under `@theme inline`.
2. Add a contrast pair to `tests/contract/design-system.test.ts` if it carries text.
3. A new record state: add it to `STATUS` in `feedback.tsx`.
4. A new component: add it here when a second screen needs it, and export it from
   `index.ts`. Prefer a variant on an existing component over a new one.

`.on-surface` marks a light surface. On Raven Teal it switches the text names to dark
values; every surface component already carries it.
