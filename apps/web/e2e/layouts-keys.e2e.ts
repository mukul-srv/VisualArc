import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, menuItem, openFirstPlan } from "./helpers";

const SLOW = { timeout: 60_000 };

test("layouts: save, replace, load, delete, and unsaved plan edits are not lost without asking", async ({ page }) => {
  test.setTimeout(240_000);
  const name = `layout-${Date.now()}`;
  await createProject(page, name);
  const tabs = page.getByRole("tablist", { name: "Open tabs" });
  const save = page.getByRole("dialog", { name: "Save layout" });
  const load = page.getByRole("dialog", { name: "Load layout" });

  await page.goto("/app/profile");
  await expect(tabs.getByRole("tab", { name: "Profile" })).toBeVisible(SLOW);
  await menuItem(page, "View", "Save layout as…");
  await save.getByLabel("Layout name").fill("mine");
  await save.getByRole("button", { name: "Save", exact: true }).click();
  await menuItem(page, "View", "Save layout as…");
  await save.getByLabel("Layout name").fill("mine");
  await save.getByRole("button", { name: "Save", exact: true }).click();
  await expect(save.getByRole("alert")).toContainText("Replace it?");
  await save.getByRole("button", { name: "Replace" }).click();
  await expect(save).toHaveCount(0);

  await openFirstPlan(page, name);
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible(SLOW);
  await page.getByRole("button", { name: "Add wall", exact: true }).click();
  await canvas.click({ position: { x: 60, y: 60 } });
  await canvas.click({ position: { x: 200, y: 60 } });
  const dirty = tabs.getByRole("tab", { name: "(unsaved changes)" });
  await expect(dirty).toBeVisible();

  await menuItem(page, "View", "Load layout");
  await load.getByRole("button", { name: "Load mine" }).click();
  const confirm = page.getByRole("alertdialog", { name: "Confirm load layout" });
  await confirm.getByRole("button", { name: "Cancel" }).click(SLOW);
  await expect(dirty).toBeVisible();
  await menuItem(page, "View", "Load layout");
  await load.getByRole("button", { name: "Load mine" }).click();
  await confirm.getByRole("button", { name: "Discard changes and load" }).click(SLOW);
  await expect(dirty).toHaveCount(0);
  await expect(tabs.getByRole("tab", { name: "Profile" })).toHaveAttribute("aria-selected", "true", SLOW);
  await expect(page).toHaveURL(/\/app\/profile$/);

  await menuItem(page, "View", "Load layout");
  await page.setViewportSize({ width: 400, height: 800 }); // after opening: the narrowed Explorer drawer covers the menu
  await expectNoA11yViolations(page);
  await load.getByRole("button", { name: "Delete mine" }).click();
  await load.getByRole("button", { name: "Confirm delete mine" }).click();
  await expect(load).toContainText("No saved layouts yet.");
});

test("shortcuts: conflict, escape and tab out, rebind, survive a reload, reset", async ({ page }) => {
  await page.goto("/app/keys");
  const change = page.getByRole("button", { name: "Change shortcut for Toggle panel" });
  const recording = page.getByRole("button", { name: "Press the new shortcut for Toggle panel" });
  await expect(change).toBeVisible(SLOW);
  await change.focus();
  await expect(change).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(recording).toBeFocused();
  await page.keyboard.press("Control+B");
  await expect(page.getByRole("listitem", { name: "Toggle panel" }).getByRole("alert")).toContainText("Toggle sidebar");
  await page.keyboard.press("Escape");
  await expect(change).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(recording).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(recording).toHaveCount(0);
  await change.click();
  await expect(recording).toBeFocused();
  await page.keyboard.press("Control+Alt+K");
  await expect(change).toBeVisible();

  await page.reload();
  await expect(change).toBeVisible(SLOW);
  const panel = page.getByRole("region", { name: "Panel", exact: true });
  await expect(panel).toHaveCount(0);
  await page.keyboard.press("Control+Alt+K");
  await expect(panel).toBeVisible();
  await page.getByRole("button", { name: "Reset shortcut for Toggle panel" }).click();
  await expect(page.getByRole("button", { name: "Reset all shortcuts" })).toBeDisabled();
  await page.setViewportSize({ width: 400, height: 800 });
  await expectNoA11yViolations(page);
});
