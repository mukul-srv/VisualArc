import { devices, expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";

test.use({ storageState: { cookies: [], origins: [] } });

test("the free demo lists rooms, provenance and issues without an account", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Roof" })).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByText("0 blocking")).toBeVisible();
  await page.getByRole("complementary", { name: "Explorer" }).getByRole("button", { name: "MAJLIS" }).click();
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await expect(inspector.getByRole("heading", { name: /MAJLIS/ })).toBeVisible();
  await expectNoA11yViolations(page);
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  for (const words of ["from your drawing", "set by you", "typical value", "worked out by us"]) {
    await expect(inspector.getByRole("listitem").filter({ hasText: words })).toBeVisible();
  }
  expect(errors).toEqual([]);
});

test("at 390 px the Inspector sheet opens and Escape closes it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  const tab = page.getByRole("tab", { name: "Properties" });
  await expect(tab).toBeHidden();
  await page.getByRole("button", { name: "Inspector", exact: true }).click();
  await expect(tab).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(tab).toBeHidden();
});

test("the demo lets the visitor change finishes, view and light", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  // light switch sits in the header beside the profile menu
  const light = page.getByRole("switch", { name: "Evening light" });
  await expect(light).toBeVisible();
  await expect(page.getByLabel("Free demo menu")).toBeVisible();
  // finishes apply live and reset
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  const sage = inspector.getByRole("button", { name: "Walls Sage" });
  await sage.click();
  await expect(sage).toHaveAttribute("aria-pressed", "true");
  await inspector.getByRole("button", { name: "This room" }).click();
  await inspector.getByRole("button", { name: "Floor Walnut" }).click();
  await inspector.getByRole("button", { name: "Furniture Navy" }).click();
  await inspector.getByLabel("Textures").uncheck();
  await inspector.getByLabel("Show furniture").uncheck();
  await inspector.getByRole("button", { name: "Reset finishes" }).click();
  await expect(sage).toHaveAttribute("aria-pressed", "false");
  await expect(inspector.getByLabel("Textures")).toBeChecked();
  // view controls: arrow keys, pan, reset
  const canvas = page.getByRole("img", { name: /3D model/ });
  await canvas.focus();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("Shift+ArrowRight");
  await page.keyboard.press("+");
  await page.getByRole("button", { name: "Reset view" }).click();
  await light.click();
  await expect(light).toHaveAttribute("aria-checked", "true");
  expect(errors).toEqual([]);
});

test("furniture is lit on load and leaves no dark marks when hidden", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  // draw and read in one task so the WebGL buffer is still valid
  const dark = () =>
    page.evaluate(() => {
      const w = window as unknown as { __demo: { draw: () => void; viewer: { renderer: { domElement: HTMLCanvasElement } } } };
      w.__demo.draw();
      const src = w.__demo.viewer.renderer.domElement;
      const c = document.createElement("canvas");
      c.width = src.width;
      c.height = src.height;
      const ctx = c.getContext("2d")!;
      ctx.drawImage(src, 0, 0);
      const px = ctx.getImageData(0, 0, c.width, c.height).data;
      let model = 0, black = 0;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] < 200) continue;
        model++;
        if (px[i] < 14 && px[i + 1] < 14 && px[i + 2] < 14) black++;
      }
      return black / model;
    });
  expect(await dark()).toBeLessThan(0.03);
  await page.getByLabel("Show furniture").uncheck();
  expect(await dark()).toBeLessThan(0.005);
});

test("walk mode moves at eye height, stays inside the walls and Escape returns to orbit", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  const walk = page.getByRole("button", { name: "Walk" });
  await walk.click();
  await expect(walk).toHaveAttribute("aria-pressed", "true");
  const pos = () =>
    page.evaluate(() => {
      const v = (window as unknown as { __demo: { viewer: { view: { walk: { x: number; z: number } | null } } } }).__demo.viewer.view.walk;
      return v && { x: v.x, z: v.z };
    });
  const start = await pos();
  await page.keyboard.down("w");
  await expect
    .poll(async () => { const p = await pos(); return Math.hypot(p!.x - start!.x, p!.z - start!.z); }, { timeout: 10_000 })
    .toBeGreaterThan(2);
  await page.keyboard.up("w");
  const end = await pos();
  expect(end!.x).toBeGreaterThan(0.1);
  expect(end!.x).toBeLessThan(15.9);
  expect(end!.z).toBeLessThan(-0.1);
  expect(end!.z).toBeGreaterThan(-11.9);
  await page.keyboard.press("Escape");
  await expect(walk).toHaveAttribute("aria-pressed", "false");
  expect(await pos()).toBeNull();
});

test("the time-of-day slider, Play and the evening switch move one dusk value", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  const slider = page.getByRole("slider", { name: "Time of day" });
  const light = page.getByRole("switch", { name: "Evening light" });
  await expect(slider).toHaveValue("0");
  await slider.focus();
  await page.keyboard.press("End");
  await expect(slider).toHaveValue("1");
  await expect(light).toHaveAttribute("aria-checked", "true");
  await expect(page.locator("body")).toHaveAttribute("data-light", "eve");
  await light.click();
  await expect(slider).toHaveValue("0", { timeout: 5000 });
  await expect(light).toHaveAttribute("aria-checked", "false");
  await page.getByRole("button", { name: "Play" }).click();
  await expect(slider).toHaveValue("1", { timeout: 15_000 });
  await page.evaluate(() => (window as unknown as { __demo: { setDusk(v: number): void } }).__demo.setDusk(0.25));
  await expect(slider).toHaveValue("0.25");
});

test("a closed door blocks the walker, E opens it and the walker passes", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Walk" }).click();
  // first door with a room on both sides: stand 0.6 m back on the swing side, face the door
  const door = await page.evaluate(() => {
    type D = { o: { start: number[]; end: number[]; toward: string }; open: boolean };
    const d = (window as unknown as { __demo: { walker: { goto(q: number[]): boolean }; doors: D[]; viewer: { view: { walk: { yaw: number } } } } }).__demo;
    for (const [i, { o }] of d.doors.entries()) {
      const mid = [(o.start[0] + o.end[0]) / 2, (o.start[1] + o.end[1]) / 2];
      const n = o.toward.endsWith("x") ? [o.toward[0] === "-" ? -1 : 1, 0] : [0, o.toward[0] === "-" ? -1 : 1];
      const far = [mid[0] - n[0] * 600, mid[1] - n[1] * 600];
      if (!d.walker.goto(far)) continue;
      if (!d.walker.goto([mid[0] + n[0] * 600, mid[1] + n[1] * 600])) continue;
      d.viewer.view.walk.yaw = Math.atan2(n[0], -n[1]);  // forward is (-sin, cos) in plan: walk along -n
      return { i, mid, n };
    }
    return null;
  });
  expect(door).not.toBeNull();
  const side = () =>
    page.evaluate(({ mid, n }) => {
      const w = (window as unknown as { __demo: { viewer: { view: { walk: { x: number; z: number } } } } }).__demo.viewer.view.walk;
      return (w.x * 1000 - mid[0]) * n[0] + (-w.z * 1000 - mid[1]) * n[1];  // mm along the swing side
    }, door!);
  const isOpen = () => page.evaluate((i) => (window as unknown as { __demo: { doors: { open: boolean }[] } }).__demo.doors[i].open, door!.i);
  expect(await side()).toBeGreaterThan(0);
  await expect(page.getByRole("status")).toHaveText("E: open door");
  await page.keyboard.down("w");
  await page.evaluate(() => new Promise<void>((r) => { let n = 0; const f = () => (++n > 90 ? r() : requestAnimationFrame(f)); f(); }));  // 90 frames of pushing the door
  await page.keyboard.up("w");
  expect(await side()).toBeGreaterThan(0);  // closed: still on the swing side
  expect(await isOpen()).toBe(false);
  await page.keyboard.press("e");
  expect(await isOpen()).toBe(true);
  await page.keyboard.down("w");
  await expect.poll(side, { timeout: 10_000 }).toBeLessThan(0);
  await page.keyboard.up("w");
});

test("Original reverts one room under an all-rooms finish, and walk starts in every room", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await inspector.getByRole("button", { name: "Walls Sage" }).click();
  await inspector.getByRole("button", { name: "This room" }).click();
  await expect(inspector.getByRole("button", { name: "Walls Sage" })).toHaveAttribute("aria-pressed", "true");
  await inspector.getByRole("button", { name: "Walls Original" }).click();
  await expect(inspector.getByRole("button", { name: "Walls Original" })).toHaveAttribute("aria-pressed", "true");
  await expect(inspector.getByRole("button", { name: "Walls Sage" })).toHaveAttribute("aria-pressed", "false");
  await inspector.getByRole("button", { name: "All rooms" }).click();
  await expect(inspector.getByRole("button", { name: "Walls Sage" })).toHaveAttribute("aria-pressed", "true");

  const walk = page.getByRole("button", { name: "Walk" });
  const pos = () => page.evaluate(() => {
    const v = (window as unknown as { __demo: { viewer: { view: { walk: { x: number; z: number } | null } } } }).__demo.viewer.view.walk;
    return v && { x: v.x, z: v.z };
  });
  const rooms = page.getByRole("complementary", { name: "Explorer" }).getByRole("button");
  for (const i of [0, 4, 6]) {
    await rooms.nth(i).click();
    await walk.click();
    const start = await pos();
    await page.keyboard.down("w");
    await expect.poll(async () => { const p = await pos(); return Math.hypot(p!.x - start!.x, p!.z - start!.z); }, { timeout: 5000 }).toBeGreaterThan(0.1);
    await page.keyboard.up("w");
    await page.keyboard.press("Escape");
  }
});

test.describe("touch", () => {
  const pixel = Object.fromEntries(Object.entries(devices["Pixel 7"]).filter(([k]) => k !== "defaultBrowserType"));
  test.use(pixel);
  test("the on-screen stick walks while held and leaves no drift when released or on exit", async ({ page }) => {
    test.setTimeout(240_000); // software GL in CI renders about 1 fps
    await page.goto("/demo");
    await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
    const stick = page.getByRole("group", { name: /Move/ });
    await expect(stick).toBeHidden();
    await page.getByRole("button", { name: "Walk" }).click();
    await expect(stick).toBeVisible();
    const pos = () => page.evaluate(() => {
      const v = (window as unknown as { __demo: { viewer: { view: { walk: { x: number; z: number } | null } } } }).__demo.viewer.view.walk;
      return v && { x: v.x, z: v.z };
    });
    const frames = (n: number) => page.evaluate((k) => new Promise<void>((done) => { const tick = (i: number) => (i ? requestAnimationFrame(() => tick(i - 1)) : done()); tick(k); }), n);
    const moved = (a: { x: number; z: number }, b: { x: number; z: number }) => Math.hypot(a.x - b.x, a.z - b.z);
    const box = (await stick.boundingBox())!;
    const [cx, cy] = [box.x + box.width / 2, box.y + box.height / 2];
    const cdp = await page.context().newCDPSession(page);
    const touch = (type: "touchStart" | "touchMove" | "touchEnd", y: number) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x: cx, y }] });
    const start = (await pos())!;
    await touch("touchStart", cy);
    await touch("touchMove", cy - 40);
    await expect.poll(async () => moved(start, (await pos())!)).toBeGreaterThan(0.2);
    await touch("touchEnd", cy);
    const stopped = (await pos())!;
    await frames(8);
    expect(moved(stopped, (await pos())!)).toBeLessThan(0.01);
    // exit while held: no drift into the next walk
    await touch("touchStart", cy);
    await touch("touchMove", cy - 40);
    await page.getByRole("button", { name: "Walk" }).evaluate((b: HTMLElement) => b.click());
    await expect(stick).toBeHidden();
    await touch("touchEnd", cy);
    await page.getByRole("button", { name: "Walk" }).click();
    const again = (await pos())!;
    await frames(8);
    expect(moved(again, (await pos())!)).toBeLessThan(0.01);
  });
});
