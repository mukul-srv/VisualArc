import { expect, test, type Page } from "@playwright/test";
import { createProject } from "./helpers";

const uid = () => `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
const SLOW = { timeout: 90_000 };

/** A drawn plan picture (a room with a cross wall, one one-line wall and its name), made in the page: no fixture file, no coordinates to match. */
async function pictureBuffer(page: Page): Promise<Buffer> {
  const b64 = await page.evaluate(async () => {
    const c = document.createElement("canvas");
    c.width = 800;
    c.height = 600;
    const g = c.getContext("2d")!;
    g.fillStyle = "#fff";
    g.fillRect(0, 0, 800, 600);
    g.fillStyle = "#000";
    for (const [x, y, w, h] of [[100, 100, 412, 12], [100, 400, 412, 12], [100, 100, 12, 312], [500, 100, 12, 312], [300, 100, 12, 312]]) g.fillRect(x, y, w, h);
    g.fillRect(112, 249, 188, 2); // one thin line between the left and the cross wall: a one-line wall
    g.font = "bold 40px sans-serif";
    g.fillText("KITCHEN", 330, 270);
    const blob: Blob = await new Promise((r) => c.toBlob((b) => r(b!), "image/png"));
    const bytes = new Uint8Array(await blob.arrayBuffer());
    let s = "";
    for (const v of bytes) s += String.fromCharCode(v);
    return btoa(s);
  });
  return Buffer.from(b64, "base64");
}

test("picture: calibrate, accept the suggested walls, rooms close, name chip, build; fits 400 px", async ({ page }) => {
  test.setTimeout(300_000);
  const name = uid();
  const pid = await createProject(page, name);
  await page.goto(`/app/projects/${pid}`);
  await page.getByText("Trace a floor from an image (scan or photo)").click();
  const form = page.getByRole("form", { name: "Trace a floor from an image" });
  await form.getByLabel("Floor name").fill("Traced");
  await form.locator("input[type=file]").setInputFiles({ name: "plan.png", mimeType: "image/png", buffer: await pictureBuffer(page) });
  await form.getByRole("button", { name: "Add traced floor" }).click();

  // scale: two clicks on the picture and a real distance
  await page.getByRole("button", { name: "Set scale" }).click();
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible(SLOW);
  const box = (await canvas.boundingBox())!;
  for (const x of [0.2, 0.8]) await canvas.click({ position: { x: box.width * x, y: box.height * 0.5 } });
  await page.getByLabel("Real distance in mm").fill("4400");
  await page.getByRole("button", { name: "Save scale" }).click();
  await expect(page.getByRole("button", { name: "Recalibrate" })).toBeVisible(SLOW);

  // suggestions are ghosts only: nothing is pending until they are accepted
  await page.getByRole("button", { name: "Suggest walls" }).click();
  const all = page.getByRole("button", { name: /^Accept all \(\d+\)$/ });
  await expect(all).toBeVisible(SLOW);
  const single = page.getByLabel("Single lines"); // off by default: the one-line wall of the picture is not a ghost
  await expect(single).not.toBeChecked();
  const n = async () => Number((await all.textContent())!.match(/\d+/)![0]);
  const count = await n();
  await single.check();
  await expect.poll(n).toBeGreaterThan(count); // the one-line wall shows as a ghost
  await single.uncheck();
  await expect.poll(n).toBe(count);
  await expect(page.getByRole("button", { name: /^Save/ })).toBeDisabled();
  await page.keyboard.press("Escape"); // dismisses them all
  await expect(all).toHaveCount(0);
  await page.getByRole("button", { name: "Suggest walls" }).click();
  await all.click();
  await expect(page.getByRole("button", { name: /^Save \(\d+ changes?\)$/ })).toBeEnabled();

  // 400 px wide: the suggestion controls and the canvas stay inside the screen
  await page.setViewportSize({ width: 400, height: 800 });
  for (const b of [page.getByRole("button", { name: /^Save \(/ }), canvas]) {
    const r = (await b.boundingBox())!;
    expect(r.x + r.width).toBeLessThanOrEqual(400 + 1);
  }
  await page.setViewportSize({ width: 1280, height: 800 });

  await page.getByRole("button", { name: /^Save \(\d+ changes?\)$/ }).click();
  await expect(page.getByRole("status").filter({ hasText: /Saved ·/ })).toBeVisible(SLOW);
  const manifest = await (await page.request.get(`/api/v1/projects/${pid}`)).json();
  const fid = manifest.floors.find((f: { name: string }) => f.name === "Traced").id;
  const plan = await (await page.request.get(`/api/v1/projects/${pid}/floors/${fid}/plan`)).json();
  expect(plan.model.walls.length).toBeGreaterThan(2);
  expect(plan.model.rooms.length).toBeGreaterThan(0); // the accepted walls close rooms
  expect(plan.model.walls.every((w: { provenance: string }) => w.provenance === "user_provided")).toBe(true);

  // the room name read from the picture is offered inside its room; a tap accepts it
  await page.getByRole("button", { name: "Name room KITCHEN" }).click();
  await page.getByRole("button", { name: /^Save \(1 change\)$/ }).click();
  await expect(page.getByRole("status").filter({ hasText: /Saved ·/ })).toBeVisible(SLOW);

  await page.goto(`/app/projects/${pid}`);
  // createProject already added a floor, so each floor row has its own "View in 3D"
  await page.getByRole("list", { name: "Floors" }).getByRole("listitem").filter({ hasText: "Traced" })
    .getByRole("button", { name: "View in 3D" }).click();
  await expect(page.getByRole("button", { name: "Model info" })).toBeVisible(SLOW);
});
