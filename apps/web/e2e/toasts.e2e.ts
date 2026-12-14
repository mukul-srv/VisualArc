import { expect, test, type Locator } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";

const SLOW = { timeout: 90_000 };
test.use({ hasTouch: true }); // the walk stick is a touch control

test("job toasts: success goes by itself, a failure stays and leads to the Jobs panel", async ({ page }) => {
  test.setTimeout(180_000);
  const toasts = page.getByRole("status", { name: "Job notifications" });
  // not through the helper: it waits for the model route, which can take longer than a success toast lives
  await page.goto("/app/new");
  await page.getByLabel("Floor plan file").setInputFiles("../../fixtures/input/fixture_a.dxf");
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  await page.getByRole("button", { name: "Create 3D model" }).click(SLOW);
  await expect(toasts).toContainText("Generate model: Done", SLOW);
  await expect(toasts).not.toContainText("Done", { timeout: 20_000 });

  await page.route("**/api/v1/jobs/uploads/*/draft", (route) => route.fulfill({ status: 500, json: { detail: "boom" } }));
  await page.getByRole("menubar", { name: "Menu" }).getByRole("menuitem", { name: "File", exact: true }).click();
  await page.getByRole("menuitem", { name: "New project", exact: true }).click();
  await page.getByLabel("Floor plan file").setInputFiles("../../fixtures/input/fixture_a.dxf");
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  await expect(toasts).toContainText("Review upload: Failed: boom", SLOW);

  await page.setViewportSize({ width: 400, height: 800 });
  const mascot = await page.getByRole("button", { name: "Mascot assistant" }).boundingBox();
  const show = toasts.getByRole("button", { name: "Show in Jobs" });
  for (const b of [show, toasts.getByRole("button", { name: "Dismiss Review upload notification" })]) {
    const box = (await b.boundingBox())!;
    expect(box.x + box.width <= mascot!.x || box.y + box.height <= mascot!.y || box.y >= mascot!.y + mascot!.height).toBe(true);
  }
  await expectNoA11yViolations(page, ["target-size"]);
  // back on the 3D view: the toast stays above the dock and the walk stick, and out of sight under an open dock menu
  await page.goBack();
  const bar = page.getByRole("toolbar", { name: "Viewer tools" });
  await expect(bar).toBeVisible(SLOW);
  const above = (el: Locator) => expect.poll(async () => { const t = (await show.boundingBox())!, b = (await el.boundingBox())!; return t.y + t.height <= b.y; }).toBe(true);
  await above(bar);
  const view = bar.getByRole("button", { name: "View", exact: true });
  await view.click();
  await expect(toasts).toHaveCSS("opacity", "0");
  await view.click();
  await expect(toasts).toHaveCSS("opacity", "1");
  await bar.getByRole("button", { name: "Walk", exact: true }).click(SLOW);
  await above(page.getByRole("group", { name: "Walk stick" }));
  const toggle = page.getByRole("button", { name: "Explorer", exact: true });
  if ((await toggle.getAttribute("aria-expanded")) === "true") await toggle.press("Enter");
  await show.click();
  await expect(page.getByRole("tab", { name: "Jobs" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tab", { name: "Jobs" })).toBeFocused();
  await expect(page.getByRole("list", { name: "Jobs" })).toContainText("Failed: boom");
  await expect(show).toHaveCount(0);
});
