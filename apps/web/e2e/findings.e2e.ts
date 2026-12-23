import { expect, test, type Page } from "@playwright/test";
import type { Finding } from "../src/lib/findings";
import type { OverlayData } from "../src/lib/overlay";
import { expectNoA11yViolations } from "./a11y";
import { createProject, openFirstPlan } from "./helpers";

const SLOW = { timeout: 90_000 };
const SHOTS = process.env.FINDINGS_SHOTS; // a folder: also save the review state as pictures
type Op = { op: string; id: string; code?: string };

/**
 * Lay two made-up findings over the real API: one on the first door (while it is a door) and one on the first drawn
 * line. The API refuses to ignore a finding that is not there, so those answers are kept here; every other edit is
 * saved for real.
 */
async function stubFindings(page: Page, pid: string) {
  let ignored: Op[] = [];
  let door: string | null = null;
  let status = { status: "to_check", open: 2, confirmed: 0 };
  // The first read of a drawing starts a parser, one per user: reads beside it on a slow machine are refused as busy.
  const [floor] = (await (await page.request.get(`/api/v1/projects/${pid}`)).json()).floors as { id: string }[];
  await expect.poll(async () => (await page.request.get(`/api/v1/projects/${pid}/floors/${floor.id}/plan`)).status(), SLOW).toBe(200);
  // false positive: the paths are written in this file
  // nosemgrep: javascript.lang.security.audit.detect-non-literal-regexp.detect-non-literal-regexp
  const api = (path: string) => new RegExp(`/api/v1(/jobs)?/projects${path}(\\?.*)?$`);

  await page.route(api(`/${pid}/floors/[^/]+/plan`), async (route) => {
    const res = await route.fetch();
    if (!res.ok()) return route.fulfill({ response: res });
    const d = (await res.json()) as OverlayData;
    const mid = (a: number, b: number) => (a + b) / 2;
    door ??= d.model.openings.find((o) => o.kind === "door")!.id;
    const o = d.model.openings.find((x) => x.id === door);
    const s = d.source.segments.find((x) => x.handle)!;
    const all: Finding[] = [
      ...(o?.kind === "door" ? [{ code: "e2e_door", message: "This door has no leaf in the drawing.", position: [mid(o.start[0], o.end[0]), mid(o.start[1], o.end[1])] as [number, number], handles: [], confirmed_by: null }] : []),
      { code: "e2e_line", message: "This line is not part of the model.", position: [mid(s.p[0], s.p[2]), mid(s.p[1], s.p[3])], handles: [s.handle!], confirmed_by: null },
    ];
    const findings = all.map((f) => ({ ...f, confirmed_by: ignored.find((i) => i.code === f.code)?.id ?? null }));
    const open = findings.filter((f) => !f.confirmed_by).length;
    status = { status: open ? "to_check" : "checked", open, confirmed: findings.length - open };
    await route.fulfill({ response: res, json: { ...d, check: { ...status, findings }, edits: [...(d.edits ?? []), ...ignored] } });
  });
  await page.route(api(`/${pid}/floors/[^/]+/edits`), async (route) => {
    const body = route.request().postDataJSON() as { edits: Op[]; base?: string[] };
    const was = new Set(ignored.map((i) => i.id));
    ignored = body.edits.filter((e) => e.op === "ignore_finding");
    await route.continue({ postData: { ...body, edits: body.edits.filter((e) => e.op !== "ignore_finding"), ...(body.base ? { base: body.base.filter((id) => !was.has(id)) } : {}) } });
  });
  await page.route(api(`/${pid}`), async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const res = await route.fetch();
    await route.fulfill({ response: res, json: { ...(await res.json()), check: status } });
  });
  await page.route(api(""), async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const res = await route.fetch();
    const list = (await res.json()) as { projects?: { id: string }[] } | { id: string }[];
    const mark = (ps: { id: string }[]) => ps.map((p) => (p.id === pid ? { ...p, check: status } : p));
    await route.fulfill({ response: res, json: Array.isArray(list) ? mark(list) : { ...list, projects: mark(list.projects ?? []) } });
  });
}

// a request still in a stub when the test ends must not fail it
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

/** The plan is drawn again for the narrow page, so its marks are where they belong. */
const fitsPhone = (page: Page) => expect.poll(async () => (await page.getByLabel("Editable plan").boundingBox())!.width).toBeLessThanOrEqual(390);

test("findings: seen on the plan, answered one by one, an ignored one can be taken back; the marks follow", async ({ page }) => {
  test.setTimeout(300_000);
  const name = `findings-${Date.now()}`;
  const pid = await createProject(page, name, "fixture_openings.dxf");
  await stubFindings(page, pid);
  await page.goto(`/app/projects/${pid}`);
  await openFirstPlan(page, name);
  const list = page.getByRole("region", { name: "Drawing check" });
  const mark = list.getByTestId("check-mark");
  await expect(mark).toContainText("2 to check", SLOW);

  // a mark on the plan and its row are one selection, by keyboard too
  const pin = page.getByRole("button", { name: /^Finding 1:/ });
  await pin.focus();
  await page.keyboard.press("Enter");
  await expect(pin).toHaveAttribute("aria-pressed", "true");
  await expect(list.getByRole("button", { name: /This door has no leaf/, pressed: true })).toBeVisible();
  await expectNoA11yViolations(page);

  if (SHOTS) {
    const size = page.viewportSize()!;
    await page.screenshot({ path: `${SHOTS}/review-desktop-light.png` });
    const theme = page.getByRole("button", { name: "Dark theme" });
    const settled = () => expect(page.locator("html")).not.toHaveAttribute("data-theming", /.*/);
    await theme.click();
    await settled();
    await page.screenshot({ path: `${SHOTS}/review-desktop-dark.png` });
    await theme.click();
    await settled();
    await page.setViewportSize({ width: 390, height: 844 });
    await fitsPhone(page);
    await list.getByRole("group", { name: "Answer finding 2" }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SHOTS}/review-phone-light.png` });
    await page.setViewportSize(size);
  }

  // ignore: counts apart, focus stays in the list, and it can be undone
  await list.getByRole("group", { name: "Answer finding 2" }).getByRole("button", { name: "Ignore" }).click();
  await expect(mark).toContainText("1 to check", SLOW);
  await expect(mark).toContainText("1 confirmed by you");
  await expect(list).toBeFocused();
  await list.getByText("1 confirmed by you", { exact: true }).click();
  await list.getByRole("button", { name: /^Undo:/ }).click();
  await expect(mark).toContainText("2 to check", SLOW);

  // an answer that changes the plan goes through the real API: the door is a window now, so its finding is gone
  await list.getByRole("group", { name: "Answer finding 1" }).getByRole("button", { name: "Window" }).click();
  await expect(mark).toContainText("1 to check", SLOW);
  await expect(list.getByText(/This door has no leaf/)).toHaveCount(0);
  await list.getByRole("group", { name: "Answer finding 1" }).getByRole("button", { name: "Ignore" }).click();
  await expect(mark).toContainText("Checked", SLOW);

  await page.goto("/app");
  await expect(page.getByRole("listitem").filter({ hasText: name }).getByTestId("check-mark")).toContainText("Checked", SLOW);
  await page.goto(`/app/projects/${pid}/model`);
  await expect(page.getByTestId("check-mark").first()).toContainText("Checked", SLOW);
});

test("findings: on a phone the list fits the width and every answer can be reached", async ({ page }) => {
  test.setTimeout(300_000);
  const name = `findings-phone-${Date.now()}`;
  const pid = await createProject(page, name, "fixture_openings.dxf");
  await stubFindings(page, pid);
  await page.goto(`/app/projects/${pid}`);
  await openFirstPlan(page, name);
  const list = page.getByRole("region", { name: "Drawing check" });
  await expect(list.getByTestId("check-mark")).toContainText("2 to check", SLOW);
  await page.setViewportSize({ width: 390, height: 844 });
  await fitsPhone(page);
  const ignore = list.getByRole("group", { name: "Answer finding 2" }).getByRole("button", { name: "Ignore" });
  await ignore.scrollIntoViewIfNeeded();
  await expect(ignore).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});
