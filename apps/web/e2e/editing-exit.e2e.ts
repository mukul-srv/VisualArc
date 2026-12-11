import { expect, test, type Page } from "@playwright/test";
import { createProject, furnitureBar as bar, menuItem, openDock, openFirstPlan, selectAPiece, viewerReady } from "./helpers";

// R4 exit gate: fix a wall and a door swing in the plan, furnish, move / swap / add / delete pieces, reload. The edits
// are still there and what is shown says which values came from the drawing and which from the user. Everything is
// found by scanning the canvases, never by fixture coordinates.
const SLOW = { timeout: 60_000 };
type At = { x: number; y: number };

/** Click across the plan in small steps (a door is a thin line) until `wanted`; returns the canvas point. */
async function findOnPlan(page: Page, wanted: () => Promise<boolean>): Promise<At> {
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible(SLOW);
  const box = (await canvas.boundingBox())!;
  for (let y = 14; y < box.height; y += 14)
    for (let x = 14; x < box.width; x += 14) {
      await canvas.click({ position: { x, y } });
      if (await wanted()) return { x, y };
    }
  throw new Error("nothing on the plan matched");
}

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

  const rooms = async () => {
    const floor = (await manifest()).floors[0].id;
    return (await (await page.request.get(`/api/v1/projects/${pid}/floors/${floor}/plan`)).json()).model.rooms.length as number;
  };
  const roomsBefore = await rooms();

  // --- the plan: a door that opens the wrong way and a wall of the wrong thickness
  await openFirstPlan(page, name);
  await page.getByRole("button", { name: "Select / move" }).click();
  const flip = selection.getByRole("button", { name: "Flip side" });
  const door = await findOnPlan(page, async () => (await flip.count()) === 1 && (await flip.isEnabled()));
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  await expect(provenance).toContainText(/Swing: .*\[from your drawing\]/, SLOW);
  const swingBefore = (await provenance.getByText(/^Swing:/).innerText()).replace(/ \[.*$/, "");
  await inspector.getByRole("tab", { name: "Properties" }).click();
  await flip.click();

  const thickness = selection.getByLabel("Thickness (mm)");
  // a partition (the thinner walls). shortcut: thickening or moving a wall other walls join opens the outline (engine
  // limit: joined lines do not follow), so an exterior wall cannot be used until the engine moves the joints with it
  const wall = await findOnPlan(page, async () => (await thickness.count()) === 1 && Number(await thickness.inputValue()) < 150);
  const wider = String(Number(await thickness.inputValue()) + 20);
  await thickness.fill(wider);
  await selection.getByRole("button", { name: "Apply", exact: true }).click();
  await page.getByRole("button", { name: "Save (2 changes)" }).click();
  await expect(page.getByText("Saved. Edits the drawing could not apply")).toBeVisible({ timeout: 90_000 });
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

  // swap it
  const other = await swap.evaluate((s: HTMLSelectElement) => [...s.options].find((o) => o.value !== s.value)!.value);
  await swap.selectOption(other);
  await saved(["move", "swap"]);

  // add a plant: it arrives selected
  await bar(page).getByRole("combobox", { name: "Add a piece to this room" }).selectOption("plant");
  await saved(["move", "swap", "add"]);
  await expect(label).toHaveText("plant", SLOW);
  await expect(label).toHaveAttribute("title", /set by you/);

  // delete a piece the user never touched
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
  await page.getByRole("button", { name: "Select / move" }).click();
  const plan = page.getByLabel("Editable plan");
  await expect(plan).toBeVisible(SLOW);
  await plan.click({ position: door });
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  await expect(provenance.getByRole("heading", { level: 2 })).toContainText("Door", SLOW);
  await expect(provenance).toContainText(/Swing: .*\[set by you\]/);
  expect(await provenance.getByText(/^Swing:/).innerText()).not.toContain(swingBefore);
  await expect(provenance).toContainText("[from your drawing]"); // the door's width was not touched
  await plan.click({ position: wall });
  await expect(provenance.getByRole("heading", { level: 2 })).toContainText("Wall");
  await expect(provenance).toContainText(new RegExp(`Thickness: ${wider}[^\\[]*\\[(set by you|edited by you)`));
});
