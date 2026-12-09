import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { openDock, viewerReady } from "./helpers";

// The viewer chrome without an account: a static model, desktop then phone. Menus, keyboard and the Model sheet.
const SLOW = { timeout: 60_000 };
const bar = (page: import("@playwright/test").Page) => page.getByRole("toolbar", { name: "Viewer tools" });

test.describe("desktop", () => {
  test.use({ viewport: { width: 1440, height: 900 }, hasTouch: false });

  test("at rest: name, info, theme, one dock; the model sheet stays closed", async ({ page }) => {
    await page.goto("/viewer?model=demo_villa");
    await expect(viewerReady(page)).toBeVisible(SLOW);
    await expect(page.getByTestId("viewer-name")).toHaveText("demo_villa");
    for (const name of ["Walk", "View", "Scene", "Tools"]) await expect(bar(page).getByRole("button", { name, exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Share", exact: true })).toHaveCount(0); // not the owner of a project
    await expect(page.getByRole("button", { name: /^Theme:/ })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Model sheet" })).toBeHidden();
    await expect(page.getByRole("button", { name: "Roof", exact: true })).toBeHidden(); // items live in their menu
  });

  test("menus open upward one at a time; Esc closes and returns focus; arrows move between items", async ({ page }) => {
    await page.goto("/viewer?model=demo_villa");
    await expect(viewerReady(page)).toBeVisible(SLOW);
    const view = await openDock(page, "View");
    await expect(page.getByRole("button", { name: "View", exact: true })).toHaveAttribute("aria-expanded", "true");
    await bar(page).getByRole("button", { name: "Scene", exact: true }).click();
    await expect(view).toBeHidden(); // one at a time
    const scene = bar(page).getByRole("group", { name: "Scene", exact: true });
    await expect(scene.getByLabel("Quality")).toBeVisible(); // Quality has its own labelled row
    await page.keyboard.press("Escape");
    await expect(scene).toBeHidden();
    await expect(bar(page).getByRole("button", { name: "Scene", exact: true })).toBeFocused();

    await page.keyboard.press("ArrowDown"); // opens and focuses the first item
    const first = scene.getByRole("button").first();
    await expect(first).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(first).not.toBeFocused();
    await page.keyboard.press("Home");
    await expect(first).toBeFocused();
    await page.mouse.click(700, 300); // a click outside closes it
    await expect(scene).toBeHidden();
  });

  test("a switch keeps its menu open and shows its state; the info popover and sheet open on request", async ({ page }) => {
    await page.goto("/viewer?model=demo_villa");
    await expect(viewerReady(page)).toBeVisible(SLOW);
    await openDock(page, "Scene");
    const sw = page.getByRole("button", { name: "Surroundings", exact: true });
    await sw.click();
    await expect(sw).toHaveAttribute("aria-pressed", "true");
    await expect(sw).toBeVisible();
    await viewerReady(page).click();
    const info = page.getByRole("dialog", { name: "Model info" });
    await expect(info).toContainText("m tall");
    await expect(page.getByRole("group", { name: "Scene", exact: true })).toBeHidden();
    await info.getByRole("button", { name: "Open model sheet" }).click();
    await expect(page.getByRole("complementary", { name: "Model sheet" })).toBeVisible();
    await page.getByRole("button", { name: "Close model sheet" }).click();
    await expect(page.getByRole("complementary", { name: "Model sheet" })).toBeHidden();
  });

  test("Time of day and lights opens the sheet at the lighting fields", async ({ page }) => {
    await page.goto("/viewer?model=demo_villa");
    await expect(viewerReady(page)).toBeVisible(SLOW);
    await (await openDock(page, "Scene")).getByRole("button", { name: "Time of day and lights" }).click();
    await expect(page.getByLabel("Latitude")).toBeVisible();
  });
});

test.describe("phone", () => {
  test.use({ viewport: { width: 400, height: 800 }, hasTouch: true, isMobile: true });

  test("one bottom bar: Walk, View, Scene, More; targets are 44 px or more; More holds the rest", async ({ page }) => {
    await page.goto("/viewer?model=demo_villa");
    await expect(viewerReady(page)).toBeVisible(SLOW);
    const names = ["Walk", "View", "Scene", "More"];
    const boxes = [];
    for (const name of names) {
      const b = await bar(page).getByRole("button", { name, exact: true }).boundingBox();
      expect(b!.height).toBeGreaterThanOrEqual(44);
      expect(b!.width).toBeGreaterThanOrEqual(44);
      boxes.push(b!);
    }
    expect(new Set(boxes.map((b) => Math.round(b.y))).size).toBe(1); // a single row, never stacked
    await expect(bar(page).getByRole("button", { name: "Tools", exact: true })).toHaveCount(0);
    const more = await openDock(page, "More");
    for (const t of ["Measure", "Record 20 s", "Render / screenshot…"]) await expect(more.getByRole("button", { name: t })).toBeVisible();
    const sheet = (await more.boundingBox())!;
    expect(sheet.x).toBeGreaterThanOrEqual(0);
    expect(sheet.x + sheet.width).toBeLessThanOrEqual(400);
    expect(sheet.y + sheet.height).toBeLessThanOrEqual(boxes[0].y);
  });
});

test("the viewer, closed and with a menu open, has no accessibility violations", async ({ page }) => {
  await page.goto("/viewer?model=demo_villa");
  await expect(viewerReady(page)).toBeVisible(SLOW);
  await expectNoA11yViolations(page);
  await openDock(page, "Scene");
  await expectNoA11yViolations(page);
});
