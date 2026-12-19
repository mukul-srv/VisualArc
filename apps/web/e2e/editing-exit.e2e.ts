import { expect, test, type Page } from "@playwright/test";
import { fit, overlayBounds, toScreen, type OverlayData } from "../src/lib/overlay";
import { hitTest, toEditModel, type EditModel, type Pt, type Selection } from "../src/lib/plan-edit";
import { createProject, furnitureBar as bar, menuItem, openDock, openFirstPlan, openInspector, selectAPiece, viewerReady } from "./helpers";

// R4 exit gate: fix a wall and a door swing in the plan, furnish, move / swap / add / delete pieces, reload. The edits
// are still there and what is shown says which values came from the drawing and which from the user. Nothing uses
// fixture coordinates: plan clicks come from the saved plan, pieces are found by scanning the 3D view.
const SLOW = { timeout: 60_000 };
test.use({ actionTimeout: 30_000 }); // a control that never comes fails at its own line, not at the test timeout

/** Click an element of the plan, placed with the editor's own fit and hit test (scanning for a thin line is slow). */
async function clickOnPlan(page: Page, plan: OverlayData, sel: Selection, from: Pt, to: Pt) {
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible(SLOW);
  const box = (await canvas.boundingBox())!;
  const [w, h] = [Math.max(200, Math.round(box.width)), Math.max(200, Math.round(box.height))]; // PlanEditor's canvas fills its container
  const [model, view] = [toEditModel(plan)!, fit(overlayBounds(plan)!, w, h)];
  const p = [0.5, 0.3, 0.7, 0.15, 0.85]
    .map((k): Pt => [from[0] + (to[0] - from[0]) * k, from[1] + (to[1] - from[1]) * k])
    .find((q) => hitTest(model, q, 1)?.id === sel.id)!;
  const [x, y] = toScreen(view, p[0], p[1]);
  await canvas.click({ position: { x: (x * box.width) / w, y: (y * box.height) / h } });
}
const mid = (e: { start: Pt; end: Pt }): Pt => [(e.start[0] + e.end[0]) / 2, (e.start[1] + e.end[1]) / 2];
const near = (a: Pt, b: Pt) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 1;
const clickDoor = (page: Page, plan: OverlayData, d: EditModel["openings"][number]) => clickOnPlan(page, plan, { kind: "opening", id: d.id }, d.start, d.end);
const clickWall = (page: Page, plan: OverlayData, w: EditModel["walls"][number]) => clickOnPlan(page, plan, { kind: "wall", id: w.id }, w.start, w.end);

const toggleDock = (page: Page, menu: string) => page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: menu, exact: true }).click();
async function topDown(page: Page) {
  await (await openDock(page, "View")).getByRole("button", { name: "Top-down" }).click();
  await toggleDock(page, "View");
}

test("editing exit: fix a wall and a door, rearrange the furniture, reload, source and user values are told apart", async ({ page }) => {
  test.setTimeout(900_000);
  const name = `exit-${Date.now()}`;
  const pid = await createProject(page, name, "fixture_openings.dxf");
  const manifest = async () => (await page.request.get(`/api/v1/projects/${pid}`)).json();
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  const selection = inspector.getByRole("region", { name: "Selection" });
  const provenance = inspector.getByRole("region", { name: "Provenance of the selection" });

  const plan = async (): Promise<OverlayData> => (await page.request.get(`/api/v1/projects/${pid}/floors/${(await manifest()).floors[0].id}/plan`)).json();
  const rooms = async () => (await plan()).model.rooms!.length;
  const drawn = await plan();
  const roomsBefore = drawn.model.rooms!.length;
  const door = toEditModel(drawn)!.openings.find((o) => o.kind === "door" && o.swing)!;
  // an exterior wall: the thickest, longest one, so the joints have to follow it
  const length = (w: { start: Pt; end: Pt }) => Math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1]);
  const wall = toEditModel(drawn)!.walls.slice().sort((a, b) => b.thickness - a.thickness || length(b) - length(a))[0];
  const wider = String(wall.thickness + 20);

  // --- plan: a door that opens the wrong way and a wall of the wrong thickness
  await openFirstPlan(page, name);
  await page.getByRole("button", { name: "Select / move" }).click();
  const flip = selection.getByRole("button", { name: "Flip side" });
  await clickDoor(page, drawn, door);
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  await expect(provenance).toContainText(/Swing: .*\[from your drawing\]/, SLOW);
  const swingBefore = (await provenance.getByText(/^Swing:/).innerText()).replace(/ \[.*$/, "");
  await inspector.getByRole("tab", { name: "Properties" }).click();
  await flip.click();

  await clickWall(page, drawn, wall);
  await selection.getByLabel("Thickness (mm)").fill(wider);
  await selection.getByRole("button", { name: "Apply", exact: true }).click();
  await page.getByRole("button", { name: "Save (2 changes)" }).click();
  await expect(page.getByText(/Saved \u00b7 (no|\d+) issue/)).toBeVisible({ timeout: 90_000 });
  expect(await rooms()).toBe(roomsBefore); // fixing the wall lost no room

  // --- furnish the saved plan
  await page.goto(`/app/projects/${pid}`);
  await page.getByRole("button", { name: "View in 3D" }).click();
  await expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });
  const furnish = await openDock(page, "Furnish");
  await furnish.getByText(/^Furnish as/).click(SLOW);
  await furnish.getByLabel("Furnish Room 1 as").selectOption({ index: 1 });
  await furnish.getByLabel("Furnish Room 2 as").selectOption({ index: 2 });
  await expect(furnish.getByRole("button", { name: "Furniture", exact: true })).toHaveAttribute("aria-pressed", "true", SLOW);
  await toggleDock(page, "Furnish");
  await topDown(page);

  const ops = async () => Object.values<{ op: string }[]>((await manifest()).furniture ?? {}).flat();
  const saved = (kinds: string[]) => expect.poll(async () => (await ops()).map((o) => o.op), { timeout: 30_000 }).toEqual(kinds);
  const label = bar(page).getByTitle(/^Placement:/);
  const source = async () => (await label.getAttribute("title")) ?? "";
  const swap = bar(page).getByRole("combobox", { name: "Swap piece" });

  // move: drag a piece that has something to be swapped for
  const grab = await selectAPiece(page, async () => (await swap.locator("option").count()) > 1);
  expect(await source()).not.toContain("set by you");
  await page.mouse.move(grab.x, grab.y);
  await page.mouse.down();
  await page.mouse.move(grab.x + 25, grab.y + 25, { steps: 5 });
  await page.mouse.up();
  await saved(["move"]);
  await expect(label).toHaveAttribute("title", /set by you/, SLOW);

  // --- swap
  const other = await swap.evaluate((s: HTMLSelectElement) => [...s.options].find((o) => o.value !== s.value)!.value);
  await swap.selectOption(other);
  await saved(["move", "swap"]);

  // --- add a plant: it arrives selected
  await bar(page).getByRole("combobox", { name: "Add a piece to this room" }).selectOption("plant");
  await saved(["move", "swap", "add"]);
  await expect(label).toHaveText("plant", SLOW);
  await expect(label).toHaveAttribute("title", /set by you/);

  // --- delete a piece the user never touched
  await selectAPiece(page, async () => !(await source()).includes("set by you"));
  await bar(page).getByRole("button", { name: "Delete piece" }).click();
  await saved(["move", "swap", "add", "delete"]);
  const before = await ops();

  // --- reload: furniture
  await page.reload();
  await expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });
  expect(await ops()).toEqual(before);
  await topDown(page);
  await selectAPiece(page, async () => (await source()).includes("set by you"));
  await selectAPiece(page, async () => !(await source()).includes("set by you"));

  // --- reload: plan, and where each value comes from
  await page.goto(`/app/projects/${pid}`);
  await menuItem(page, "View", "Close all tabs").catch(() => {});
  await openFirstPlan(page, name);
  await openInspector(page); // a fresh page load collapses it again
  await page.getByRole("button", { name: "Select / move" }).click();
  const after = await plan();
  const edited = toEditModel(after)!;
  await clickDoor(page, after, edited.openings.find((o) => o.kind === "door" && near(mid(o), mid(door)))!);
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  await expect(provenance.getByRole("heading", { level: 2 })).toContainText("Door", SLOW);
  await expect(provenance).toContainText(/Swing: .*\[set by you\]/);
  expect(await provenance.getByText(/^Swing:/).innerText()).not.toContain(swingBefore);
  await expect(provenance).toContainText("[from your drawing]"); // the door's width was not touched
  await clickWall(page, after, edited.walls.find((w) => w.thickness === Number(wider))!);
  await expect(provenance.getByRole("heading", { level: 2 })).toContainText("Wall");
  await expect(provenance).toContainText(new RegExp(`Thickness: ${wider}[^\\[]*\\[(set by you|edited by you)`));
});
