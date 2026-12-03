import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, menuItem, openFirstPlan } from "./helpers";

test("split: 2D|3D side by side, focus drives URL, inspector and undo; a dirty editor survives narrow, move and reload keeps the split", async ({ page }) => {
  test.setTimeout(240_000);
  const name = `split-${Date.now()}`;
  await createProject(page, name);
  await openFirstPlan(page, name);
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Add wall", exact: true }).click();
  await canvas.click({ position: { x: 60, y: 60 } });
  await canvas.click({ position: { x: 200, y: 60 } });
  const save = page.getByRole("button", { name: /^Save \(1 change\)/ });
  await expect(save).toBeVisible();

  await menuItem(page, "View", "Open to the side");
  const left = page.getByRole("tablist", { name: "Left group tabs" });
  const right = page.getByRole("tablist", { name: "Right group tabs" });
  const viewer = page.getByRole("toolbar", { name: "Viewer tools" });
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  const render = inspector.getByRole("button", { name: "Render / screenshot…" });
  await expect(viewer).toBeVisible({ timeout: 60_000 });
  await expect(canvas).toBeVisible();
  await expect(page).toHaveURL(/\/model\?floor=/, { timeout: 30_000 }); // the dev server compiles routes slowly under load
  await expect(right.getByRole("tab", { name: /\(3D\)/, selected: true })).toBeVisible();
  await expect(left.getByRole("tab", { name: /\(plan\)/, selected: true })).toBeVisible();
  await expect(render).toBeVisible(); // the 3D group has focus
  await expectNoA11yViolations(page);

  // 3D focused: undo does not reach the plan editor
  await page.keyboard.press("Control+Z");
  await expect(save).toBeVisible();

  // clicking in the plan group moves focus there
  await page.getByRole("heading", { level: 1, name: /^Edit plan:/ }).click();
  await expect(page).toHaveURL(/\/plan\//, { timeout: 30_000 });
  await expect(render).toHaveCount(0);
  await expect(viewer).toBeVisible(); // still on screen
  await page.keyboard.press("Control+Z");
  await expect(save).toHaveCount(0);
  await page.keyboard.press("Control+Shift+Z");
  await expect(save).toBeVisible();

  // narrow: one group, nothing lost; wide again: the split returns
  const size = page.viewportSize()!;
  await page.setViewportSize({ width: 800, height: size.height });
  await expect(right).toHaveCount(0);
  await expect(page.getByRole("tablist", { name: "Open tabs" })).toBeVisible();
  await expect(save).toBeVisible();
  await expect(viewer).toBeHidden();
  await page.setViewportSize(size);
  await expect(right).toBeVisible();
  await expect(save).toBeVisible();

  // moving the dirty editor does not remount it
  await menuItem(page, "View", "Move to other group");
  await expect(right.getByRole("tab", { name: /\(plan\)/ })).toBeVisible();
  await expect(save).toBeVisible();
  await menuItem(page, "View", "Close split");
  await expect(right).toHaveCount(0);
  await expect(save).toBeVisible();
  await menuItem(page, "View", "Move to other group");
  await expect(right).toBeVisible();

  // reload keeps both groups
  page.on("dialog", (d) => d.accept()); // the unsaved-changes prompt
  await page.reload();
  await expect(right.getByRole("tab", { name: /\(plan\)/, selected: true })).toBeVisible({ timeout: 60_000 });
  await expect(left).toBeVisible();
  await expect(page.getByRole("separator", { name: "Resize editor groups" })).toBeVisible();
});
