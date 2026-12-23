import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { openDock } from "./helpers";
import { closeDock, differsFrom, manifest, openProject3d, settled, SLOW } from "./qa-viewer-helpers";

// QA sweep of the viewer on a user's saved project, end to end. Intended behaviour comes from the UI and HELP text.

test.describe("exports", () => {
  test.setTimeout(240_000);
  let pid = "";
  test.beforeEach(async ({ page }) => {
    pid = await openProject3d(page, `qa-exp-${Date.now()}`);
  });

  for (const [fmt, ext] of [["OBJ", ".obj"], ["IFC", ".ifc"]] as const) {
    test(`Export ${fmt} downloads a non-empty ${ext} file`, async ({ page }) => {
      const tools = await openDock(page, "Tools");
      const [dl] = await Promise.all([page.waitForEvent("download", SLOW), tools.getByRole("link", { name: `Export ${fmt}` }).click()]);
      expect(dl.suggestedFilename().toLowerCase()).toMatch(new RegExp(`\\${ext}$`));
      expect(await dl.failure()).toBeNull();
      const body = readFileSync((await dl.path())!);
      expect(body.length).toBeGreaterThan(100);
      expect(body.toString("utf8")).toMatch(fmt === "OBJ" ? /^v /m : /^ISO-10303-21/);
    });
  }

  test("Export room areas downloads a table with a row per room", async ({ page }) => {
    const tools = await openDock(page, "Tools");
    const [dl] = await Promise.all([page.waitForEvent("download", SLOW), tools.getByRole("link", { name: "Export room areas" }).click()]);
    expect(dl.suggestedFilename()).toMatch(/\.csv$/);
    const rows = readFileSync((await dl.path())!, "utf8").trim().split(/\r?\n/);
    expect(rows[0]).toContain("Floor,Room,Area (m²)");
    expect(rows.length).toBeGreaterThan(1);
  });

  test("Export GLB is offered next to OBJ and IFC and downloads a glTF file", async ({ page }) => {
    const tools = await openDock(page, "Tools");
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 5000 }), tools.getByRole("button", { name: "Export GLB" }).click({ timeout: 5000 })]);
    expect(dl.suggestedFilename().toLowerCase()).toMatch(/\.glb$/);
    expect(readFileSync((await dl.path())!).toString("latin1", 0, 4)).toBe("glTF");
  });

  test("the floor's GLB artifact is a non-empty binary glTF", async ({ page }) => {
    const m = await manifest(page, pid);
    const res = await page.request.get(`/api/v1/generations/${m.floors[0].generation_id}/artifacts/glb`);
    expect(res.ok()).toBe(true);
    const body = await res.body();
    expect(body.length).toBeGreaterThan(100);
    expect(body.toString("latin1", 0, 4)).toBe("glTF");
  });
});

test("measure: two clicks on the model show a distance", async ({ page }) => {
  test.setTimeout(240_000);
  await openProject3d(page, `qa-meas-${Date.now()}`);
  const tools = await openDock(page, "Tools");
  const measure = tools.getByRole("button", { name: "Measure", exact: true });
  await measure.click();
  await expect(measure).toHaveAttribute("aria-pressed", "true");
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await expect(inspector.getByText("click point A, then point B")).toBeVisible();
  const box = (await page.locator("canvas").first().boundingBox())!;
  const total = inspector.getByText(/^total [\d.]+ mm/);
  let n = 0;
  for (let y = 0.3; y < 0.8 && !(await total.isVisible()); y += 0.05)
    for (let x = 0.3; x < 0.7 && !(await total.isVisible()); x += 0.05) {
      await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
      n++;
    }
  expect(n).toBeGreaterThan(1);
  await expect(total).toBeVisible();
  const mm = Number((await total.innerText()).match(/total ([\d.]+) mm/)![1]);
  expect(mm).toBeGreaterThan(0);
  await expect(inspector.getByText(/horizontal [\d.]+ mm, vertical [\d.]+ mm/)).toBeVisible();
  await expect(inspector.getByText(/snap: A \w+, B \w+/)).toBeVisible();
});

test.describe("dock switches change the scene", () => {
  test.setTimeout(300_000);

  test("Roof and Facade: each switch flips its pressed state and redraws the model", async ({ page }) => {
    await openProject3d(page, `qa-sw-${Date.now()}`);
    for (const [menu, item] of [["View", "Roof"], ["Scene", "Facade"]] as const) {
      const panel = await openDock(page, menu);
      const sw = panel.getByRole("button", { name: item, exact: true });
      await expect(sw).toHaveAttribute("aria-pressed", "true", SLOW); // on by default
      await closeDock(page, menu);
      const before = await settled(page);
      await (await openDock(page, menu)).getByRole("button", { name: item, exact: true }).click();
      await expect(sw).toHaveAttribute("aria-pressed", "false");
      await closeDock(page, menu);
      await differsFrom(page, before);
      const off = await settled(page);
      await (await openDock(page, menu)).getByRole("button", { name: item, exact: true }).click();
      await expect(sw).toHaveAttribute("aria-pressed", "true");
      await closeDock(page, menu);
      await differsFrom(page, off);
    }
  });

  test("Ceiling: only while walking; the switch redraws the view", async ({ page }) => {
    await openProject3d(page, `qa-ceil-${Date.now()}`);
    const ceiling = (await openDock(page, "View")).getByRole("button", { name: "Ceiling", exact: true });
    await expect(ceiling).toBeDisabled(); // HELP: "Show or hide the ceilings while walking"
    await closeDock(page, "View");
    const walk = dockBarWalk(page);
    await expect(walk).toBeEnabled(SLOW);
    await walk.click();
    await expect(page.getByRole("button", { name: "Exit walk" })).toBeVisible();
    await openDock(page, "View");
    await expect(ceiling).toBeEnabled();
    const was = await ceiling.getAttribute("aria-pressed");
    await closeDock(page, "View");
    // look up (drag one way, then the other) until a ceiling can be in view; the switch must then redraw it
    const box = (await page.locator("canvas").first().boundingBox())!;
    const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    let changed = false;
    for (const dy of [-250, 500]) {
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      await page.mouse.move(cx, cy + dy, { steps: 10 });
      await page.mouse.up();
      const before = await settled(page);
      await (await openDock(page, "View")).getByRole("button", { name: "Ceiling", exact: true }).click();
      await expect(ceiling).toHaveAttribute("aria-pressed", was === "true" ? "false" : "true");
      await closeDock(page, "View");
      const after = await settled(page);
      changed = !after.equals(before);
      await (await openDock(page, "View")).getByRole("button", { name: "Ceiling", exact: true }).click();
      await closeDock(page, "View");
      if (changed) break;
    }
    expect(changed).toBe(true);
  });
});

const dockBarWalk = (page: import("@playwright/test").Page) => page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "Walk", exact: true });

test("finishes and lighting on a saved project survive a reload", async ({ page }) => {
  test.setTimeout(300_000);
  const pid = await openProject3d(page, `qa-keep-${Date.now()}`);
  const inspector = page.getByRole("complementary", { name: "Inspector" });

  // a finish: pick an element, set its material
  const material = inspector.getByLabel("Material");
  const box = (await page.locator("canvas").first().boundingBox())!;
  let wanted: string | null = null;
  // re-pick on retry: a model still settling can drop the selection
  await expect(async () => {
    // after each click give the (slow, software-GL) pick time to select, or the next click can deselect it
    const picked = () => material.first().waitFor({ state: "visible", timeout: 3000 }).then(() => true, () => false);
    let found = await material.first().isVisible();
    for (let y = 0.35; y < 0.75 && !found; y += 0.1)
      for (let x = 0.3; x < 0.75 && !found; x += 0.1) {
        await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
        found = await picked();
      }
    wanted = await material.first().locator("option").nth(1).getAttribute("value", { timeout: 5000 });
    await material.first().selectOption({ index: 1 }, { timeout: 5000 });
  }).toPass({ timeout: 150_000 });
  await expect.poll(async () => Object.values((await manifest(page, pid)).materials ?? {}), { timeout: 30_000 }).toEqual([wanted]);

  // lighting: site location and north
  await (await openDock(page, "Scene")).getByRole("button", { name: "Time of day and lights" }).click();
  await inspector.getByLabel("Latitude").fill("25.2");
  await inspector.getByLabel("Longitude").fill("55.3");
  await inspector.getByLabel("North angle").fill("90");
  await inspector.getByRole("button", { name: "Save location, north and lights" }).click();
  await expect(inspector.getByRole("button", { name: "Saved", exact: true })).toBeVisible();
  await expect.poll(async () => (await manifest(page, pid)).lighting, { timeout: 30_000 }).toMatchObject({ location: { latitude: 25.2, longitude: 55.3 }, north_deg: 90 });

  await page.reload();
  await expect(page.getByRole("button", { name: "Model info" })).toBeVisible(SLOW);
  await (await openDock(page, "Scene")).getByRole("button", { name: "Time of day and lights" }).click();
  await expect(inspector.getByLabel("Latitude")).toHaveValue("25.2");
  await expect(inspector.getByLabel("Longitude")).toHaveValue("55.3");
  await expect(inspector.getByLabel("North angle")).toHaveValue("90");
  const m = await manifest(page, pid);
  expect(Object.values(m.materials)).toEqual([wanted]);
});
