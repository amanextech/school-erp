/** Shared helpers for the SCH-025 / SCH-035 / SCH-026 browser specs (disposable stack, synthetic data). */
import { expect, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, signIn } from "./support";

export const PW = process.env.E2E_WS_PASSWORD ?? "";

export interface Ids { org: number; school: number }
export const ids: Record<"A" | "B" | "O", Ids> = { A: { org: 0, school: 0 }, B: { org: 0, school: 0 }, O: { org: 0, school: 0 } };

export async function login(page: Page, who: string) {
  await page.context().clearCookies();
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

export async function learn(page: Page) {
  const listed = (await apiFromPage(page, "GET", "/api/v1/auth/workspaces")).json as unknown as {
    workspaces?: Record<string, unknown>[];
  } | null;
  const keys = [["A", "Alpha"], ["B", "Beta"], ["O", "Other"]] as const;
  const orgs = new Set<number>();
  const fromUrl = /\/trusts\/(\d+)/.exec(page.url());
  if (fromUrl) orgs.add(Number(fromUrl[1]));
  for (const w of listed?.workspaces ?? []) {
    const org = Number(w.organization_id ?? w.trust_id ?? w.organization ?? 0);
    if (org) orgs.add(org);
    const school = Number(w.school_id ?? 0);
    const name = String(w.school_name ?? w.school_display_name ?? "");
    for (const [key, suffix] of keys) if (school && org && name.endsWith(suffix)) ids[key] = { org, school };
  }
  for (const org of orgs) {
    const schools = (await apiFromPage(page, "GET", `/api/v1/organizations/${org}/schools?limit=100`)).json as unknown as {
      items?: { id: number; display_name: string }[];
    } | null;
    for (const row of schools?.items ?? []) {
      for (const [key, suffix] of keys) if (row.display_name.endsWith(suffix)) ids[key] = { org, school: row.id };
    }
  }
  expect(ids.A.org, `no Alpha found; url ${page.url()}; workspaces ${JSON.stringify(listed)}`).toBeGreaterThan(0);
}

export const orgApi = (page: Page, method: string, org: number, rest: string, body?: unknown) =>
  apiFromPage(page, method, `/api/v1/organizations/${org}/${rest}`, body);
export const schoolApi = (page: Page, method: string, s: Ids, rest: string, body?: unknown) =>
  apiFromPage(page, method, `/api/v1/organizations/${s.org}/schools/${s.school}/${rest}`, body);

export type Json = Record<string, unknown> & { id: number; row_version: number };
export const asJson = (r: { json: Record<string, unknown> | null }) => r.json as unknown as Json;

/** A School's configuration, one class with two sections, and an academic year that uses it. */
export async function buildAcademics(page: Page, s: Ids, tag: string, startYear = 2026) {
  const cfg = await schoolApi(page, "POST", s, "academic-configs", {
    config_code: `CFG-${tag}`, name: `Plan configuration ${tag}`, effective_from: `${startYear}-04-01`, effective_to: null,
  });
  expect(cfg.status, JSON.stringify(cfg.json)).toBe(201);
  const config = asJson(cfg);
  const cls = await schoolApi(page, "POST", s, `academic-configs/${config.id}/classes`, {
    class_code: `C${tag}`, name: `Class ${tag}`, display_order: 1, allows_streams: false,
  });
  expect(cls.status, JSON.stringify(cls.json)).toBe(201);
  const klass = asJson(cls);
  const sections: Json[] = [];
  for (const code of ["A", "B"]) {
    const sec = await schoolApi(page, "POST", s, `academic-configs/${config.id}/sections`, {
      section_code: code, name: `Section ${code}`, class_id: klass.id, display_order: 1,
    });
    expect(sec.status, JSON.stringify(sec.json)).toBe(201);
    sections.push(asJson(sec));
  }
  const yr = await schoolApi(page, "POST", s, "academic-years", {
    year_code: `${tag}-27`, name: `Year ${tag}`, starts_on: `${startYear}-04-01`, ends_on: `${startYear + 1}-03-31`, academic_config_id: config.id,
  });
  expect(yr.status, JSON.stringify(yr.json)).toBe(201);
  return { config, klass, sections, year: asJson(yr) };
}
