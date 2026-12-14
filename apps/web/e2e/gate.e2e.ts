import { expect, test, type Page } from "@playwright/test";
import { changed, createProject, e2eEmail, openDock, still, touch, viewerReady } from "./helpers";

// R3 exit gate, all on a phone: register, upload, save, furnish, bake, switch light, walk, open a door,
// reload, then the same model through the read-only link. The bake itself is e2e/stub-bake.py (no Blender in CI).
const phone = { viewport: { width: 400, height: 800 }, hasTouch: true, isMobile: true };
test.use({ ...phone, storageState: { cookies: [], origins: [] } });

type Opening = { kind: string; swing?: { opens_toward: string } | null; span: { start: number[]; end: number[] } };

/** Save a view 1 m from a door of the model's own drawing, on the side it swings away from, facing it. */
async function saveDoorView(page: Page, pid: string) {
  const floor = (await (await page.request.get(`/api/v1/projects/${pid}`)).json()).floors[0];
  const canonical = await (await page.request.get(`/api/v1/generations/${floor.generation_id}/artifacts/canonical`)).json();
  const door = (canonical.buildings[0].floors[0].openings as Opening[]).find((o) => o.kind === "door" && o.swing)!;
  const [axis, sign] = [door.swing!.opens_toward[1], door.swing!.opens_toward[0] === "-" ? -1 : 1];
  const [tx, ty] = axis === "x" ? [sign, 0] : [0, sign];
  const [x, y] = [0, 1].map((i) => (door.span.start[i] + door.span.end[i]) / 2000); // plan mm to m
  const res = await page.request.post(`/api/v1/projects/${pid}/viewpoints`, {
    // plan (x, y) is three (x, -y); the eye is 1.6 m up; yaw 0 looks along -z
    data: { name: "Door", floor_id: floor.id, pos: [x - tx, 1.6, -(y - ty)], yaw: Math.atan2(-tx, ty), pitch: 0 },
  });
  expect(res.status()).toBe(201);
}

/** Jump to the saved view while walking, and let the picture settle. */
async function goToDoor(page: Page) {
  const menu = await openDock(page, "More");
  const go = menu.getByRole("button", { name: "Go to Door" });
  if (!(await go.isVisible())) await menu.getByText(/^Saved views/).tap();
  await go.tap();
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "More", exact: true }).tap();
  await expect(menu).toBeHidden();
  return still(page);
}

async function walkAndOpenDoor(page: Page) {
  await page.getByRole("button", { name: "Walk", exact: true }).tap();
  const stick = page.getByRole("group", { name: "Walk stick" });
  await expect(stick).toBeVisible();
  const cdp = await page.context().newCDPSession(page);
  const box = (await stick.boundingBox())!;
  const centre = { x: box.x + box.width / 2, y: box.y + box.height / 2, id: 1 };
  // backwards from the door: the one direction known to be clear
  let before = await goToDoor(page);
  await touch(cdp, "touchStart", [centre]);
  await touch(cdp, "touchMove", [{ ...centre, y: centre.y + 50 }]);
  await changed(page, before);
  await touch(cdp, "touchEnd", []);

  before = await goToDoor(page);
  // level with the eye, so the tap cannot be a walk-to-floor: only the door can change the picture
  await page.touchscreen.tap(page.viewportSize()!.width / 2, page.viewportSize()!.height / 2);
  await changed(page, before);
  await still(page);
  await expect(page.getByText(/Too far from the door|stays closed|do not open/)).toHaveCount(0);
  await page.getByRole("button", { name: "Exit walk" }).tap();
}

async function switchLight(page: Page) {
  const scene = await openDock(page, "Scene");
  const light = scene.getByRole("combobox", { name: /^Light/ });
  await expect(light).toHaveValue("day", { timeout: 60_000 });
  await expect(scene.getByRole("button", { name: "Bake lighting" })).toHaveCount(0);
  const day = await still(page);
  await light.selectOption("eve");
  await changed(page, day);
  await light.selectOption("day");
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "Scene", exact: true }).tap();
}

test("a phone user uploads a plan, furnishes, bakes and walks it", async ({ page, browser }) => {
  test.setTimeout(600_000);
  await page.goto("/register");
  await page.getByLabel("Email").fill(e2eEmail("gate"));
  await page.getByLabel("Password", { exact: true }).fill("e2e-password-1234");
  await page.getByRole("checkbox", { name: /I am 18/ }).check();
  await page.getByRole("button", { name: "Create account" }).tap();
  await expect(page).toHaveURL(/\/app/, { timeout: 30_000 });

  const pid = await createProject(page, `gate-${Date.now()}`, "fixture_openings.dxf");
  await saveDoorView(page, pid);
  await page.reload(); // the project page must know the new view
  await page.getByRole("button", { name: "View in 3D" }).tap();
  await expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });

  const more = await openDock(page, "More");
  // the fixture's rooms are unnamed ("Room 1"), so nothing is guessed: the user says what each one is
  await more.getByText(/^Furnish as/).tap({ timeout: 60_000 });
  await more.getByLabel("Furnish Room 1 as").selectOption({ index: 1 });
  await more.getByLabel("Furnish Room 2 as").selectOption({ index: 2 });
  await expect(more.getByRole("button", { name: "Furniture", exact: true })).toHaveAttribute("aria-pressed", "true", { timeout: 60_000 });
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "More", exact: true }).tap();

  const scene = await openDock(page, "Scene");
  await scene.getByRole("button", { name: "Bake lighting" }).tap({ timeout: 60_000 });
  await openDock(page, "Scene");
  await expect(scene.getByRole("combobox", { name: /^Light/ })).toBeVisible({ timeout: 480_000 });
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "Scene", exact: true }).tap();
  await switchLight(page);
  await walkAndOpenDoor(page);

  await page.reload();
  await expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });
  await switchLight(page);

  await page.goto(`/projects/${pid}`);
  await page.getByRole("tab", { name: "Sharing" }).tap();
  await page.getByRole("button", { name: "Create read-only link" }).tap();
  const link = new URL(await page.getByLabel("Share link").inputValue(), page.url()).toString();
  const ctx = await browser.newContext({ ...phone, storageState: { cookies: [], origins: [] } });
  const guest = await ctx.newPage();
  await guest.goto(link);
  await expect(viewerReady(guest)).toBeVisible({ timeout: 90_000 });
  await switchLight(guest); // baked light, and no Bake button
  await walkAndOpenDoor(guest);
  await ctx.close();
});
