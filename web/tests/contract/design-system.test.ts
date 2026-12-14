// @vitest-environment node
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync("src/design-system/themes.css", "utf8");

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory()
      ? sources(join(dir, entry.name))
      : /\.tsx?$/.test(entry.name)
        ? [join(dir, entry.name).replaceAll("\\", "/")]
        : [],
  );
}
const matching = (files: string[], pattern: RegExp) =>
  files.filter((file) => pattern.test(readFileSync(file, "utf8")));

/** The `--ds-*` values declared in the block that starts with this selector. */
function block(selector: string) {
  const start = css.indexOf(`${selector} {`);
  expect(start, selector).toBeGreaterThanOrEqual(0);
  const body = css.slice(start, css.indexOf("\n}", start));
  return Object.fromEntries(
    [...body.matchAll(/--ds-([a-z-]+): ([^;]+);/g)].map(([, name, value]) => [name, value]),
  );
}

const skyOcean = block('[data-theme="sky-ocean"]');
const ravenPage = block('[data-theme="raven-teal"]');
const ravenSurface = { ...ravenPage, ...block('[data-theme="raven-teal"] .on-surface') };

const luminance = (hex: string) => {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
};

describe("Theme tokens", () => {
  it("defines the approved colours of both themes", () => {
    const brand = (theme: Record<string, string>) =>
      [theme["brand-main"], theme["brand-secondary"], theme["brand-accent"]];
    expect(brand(skyOcean)).toEqual(["#eaf4fb", "#0b4a6f", "#ff6b5a"]);
    expect(brand(ravenPage)).toEqual(["#16292b", "#9fb3ab", "#ff8a1f"]);
    expect([ravenPage.canvas, ravenPage.nav, ravenPage.accent]).toEqual(brand(ravenPage));
  });

  it("makes Sky / Ocean / Coral the default", () => {
    expect(css).toContain(':root,\n[data-theme="sky-ocean"]'.replace("\n", css.includes("\r\n") ? "\r\n" : "\n"));
  });

  it("gives both themes the same set of names", () => {
    expect(Object.keys(ravenPage).sort()).toEqual(Object.keys(skyOcean).sort());
    const published = [...css.matchAll(/--(?:color|shadow)-[a-z-]+: var\(--ds-([a-z-]+)\)/g)];
    expect(published.length).toBeGreaterThan(30);
    expect(published.filter(([, name]) => !(name in skyOcean))).toEqual([]);
  });

  const READABLE: [text: string, background: string][] = [
    ["text", "canvas"],
    ["text-muted", "canvas"],
    ["heading", "canvas"],
    ["link", "canvas"],
    ["danger-text", "canvas"],
    ["nav-text", "nav"],
    ["nav-muted", "nav"],
    ["nav-text", "nav-hover"],
    ["on-action", "action"],
    ["on-action", "action-hover"],
    ["on-accent", "accent"],
    ["on-accent", "accent-hover"],
    ["on-danger", "danger"],
    ["danger", "danger-tint"],
    ["success", "success-tint"],
    ["warning", "warning-tint"],
    ["neutral-ink", "neutral-tint"],
    ["info-ink", "info-tint"],
  ];
  const ON_SURFACE = ["text", "text-muted", "heading", "link", "danger-text"].flatMap(
    (text) => [["surface", text], ["surface-muted", text]].map(([bg, t]) => [t, bg]),
  );

  describe.each([
    ["Sky / Ocean / Coral", skyOcean, skyOcean],
    ["Raven Teal", ravenPage, ravenSurface],
  ])("%s", (_name, page, surface) => {
    it.each(READABLE)("%s is readable on %s (WCAG AA)", (text, background) => {
      expect(contrast(page[text], page[background])).toBeGreaterThanOrEqual(4.5);
    });

    it.each(ON_SURFACE)("%s is readable on %s inside a card (WCAG AA)", (text, background) => {
      expect(contrast(surface[text], surface[background])).toBeGreaterThanOrEqual(4.5);
    });

    it("keeps control outlines and focus rings visible (3:1)", () => {
      expect(contrast(surface.field, surface.surface)).toBeGreaterThanOrEqual(3);
      expect(contrast(page.focus, page.canvas)).toBeGreaterThanOrEqual(3);
      expect(contrast(surface["focus-surface"], surface.surface)).toBeGreaterThanOrEqual(3);
      expect(contrast(page["nav-text"], page.nav)).toBeGreaterThanOrEqual(3);
    });
  });
});

describe("One design system", () => {
  const all = sources("src");
  const outside = all.filter((file) => !file.startsWith("src/design-system/"));

  it("keeps every file on the tokens: no raw palette, gradient, glass or heavy shadow", () => {
    const banned =
      /\b(bg|text|border|ring|accent|from|to)-(zinc|slate|gray|neutral|indigo|blue|sky|emerald|green|amber|yellow|red|rose|orange|teal)-\d{2,3}\b|(bg|text|border)-(white|black)\b|\[#[0-9a-fA-F]{3,8}\]|gradient|backdrop-blur|shadow-(md|lg|xl|2xl)\b/;
    expect(matching(all, banned)).toEqual([]);
  });

  it("holds no business rules, API calls or session logic", () => {
    const design = all.filter((file) => file.startsWith("src/design-system/"));
    expect(design.length).toBeGreaterThan(5);
    expect(matching(design, /@\/(lib|components|app)\b|from "\.\.\/|fetch\(/)).toEqual([]);
  });

  it("is imported only through its one entry point", () => {
    expect(matching(outside, /from "@\/design-system\//)).toEqual([]);
  });

  it("prevents new raw controls outside the design system", () => {
    // Existing Platform and legal markup, recorded by file and element.
    const legacyControls = {
      "src/components/legal/legal-page-layout.tsx": { button: 1 },
      "src/components/platform/pages/account.tsx": { button: 3, input: 2 },
      "src/components/platform/pages/governance.tsx": { button: 12, input: 25, select: 8 },
      "src/components/platform/pages/legal.tsx": { button: 10, input: 4, table: 1, textarea: 1 },
      "src/components/platform/pages/onboarding.tsx": { button: 8, input: 2 },
      "src/components/platform/pages/operators.tsx": { button: 11, input: 5, select: 2 },
      "src/components/platform/pages/privacy.tsx": { button: 2, input: 1, select: 2 },
      "src/components/platform/pages/registry.tsx": { button: 4, input: 3, select: 2, textarea: 1 },
      "src/components/platform/shell.tsx": { button: 8 },
      "src/components/platform/ui.tsx": { button: 4, table: 1 },
    };
    const actual: Record<string, Record<string, number>> = {};
    for (const file of outside) {
      const matches = readFileSync(file, "utf8").matchAll(/<(button|input|select|textarea|table|dialog)\b/g);
      for (const [, element] of matches) {
        const counts = actual[file] ??= {};
        counts[element] = (counts[element] ?? 0) + 1;
      }
    }
    expect(actual).toEqual(legacyControls);
  });
});
