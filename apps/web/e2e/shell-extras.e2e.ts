import { expect, test, type Page } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, generateFixture } from "./helpers";

const uid = () => `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
const EXPECT = { timeout: 30_000 };

async function menuItem(page: Page, group: string, item: string) {
  const menu = page.getByRole("navigation", { name: "Menu" });
  await menu.getByText(group, { exact: true }).click();
  await menu.getByRole("button").filter({ hasText: item }).click();
  await page.keyboard.press("Escape"); // the <details> menu stays open after a click
}

test("plan tab: menu undo/redo reach the editor, Close and Discard confirm, delete warns, narrow inspector shows content", async ({ page }) => {
  test.setTimeout(150_000);
  const name = uid();
  await createProject(page, name);
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await tree.getByRole("treeitem", { name }).click();
  await tree.getByRole("treeitem", { level: 3, expanded: false }).click();
  await tree.getByRole("treeitem", { name: "2D plan" }).click();
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  const addWall = async () => {
    await page.getByRole("button", { name: "Add wall", exact: true }).click();
    await canvas.click({ position: { x: 60, y: 60 } });
    await canvas.click({ position: { x: 200, y: 60 } });
  };
  const saveButton = page.getByRole("button", { name: /^Save \(1 change\)/ });

  await addWall();
  await expect(saveButton).toBeVisible(EXPECT);
  await menuItem(page, "Edit", "Undo"); // the Edit menu dispatches to the active plan editor
  await expect(saveButton).toHaveCount(0, EXPECT);
  await menuItem(page, "Edit", "Redo");
  await expect(saveButton).toBeVisible(EXPECT);

  // in-editor Close asks first, Cancel keeps the edit
  const editor = page.getByRole("region", { name: /^Edit plan:/ });
  await editor.getByRole("button", { name: "Close", exact: true }).click();
  const closeDialog = page.getByRole("alertdialog", { name: "Confirm close" });
  await expect(closeDialog).toBeVisible(EXPECT);
  await closeDialog.getByRole("button", { name: "Cancel" }).click();
  await expect(saveButton).toBeVisible(EXPECT);

  // Discard asks, Cancel keeps, confirm drops the edit
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  const discardDialog = page.getByRole("alertdialog", { name: "Confirm discard" });
  await expect(discardDialog).toBeVisible(EXPECT);
  await discardDialog.getByRole("button", { name: "Cancel" }).click();
  await expect(saveButton).toBeVisible(EXPECT);
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await page.getByRole("alertdialog", { name: "Confirm discard" }).getByRole("button", { name: "Discard changes" }).click();
  await expect(saveButton).toHaveCount(0, EXPECT);

  // deleting the project warns about the open plan tab with unsaved edits
  await addWall();
  await expect(saveButton).toBeVisible(EXPECT);
  await tree.getByRole("treeitem", { name }).click();
  await page.getByRole("group", { name: "Project actions" }).getByText(`Actions for ${name}`).click();
  await page.getByRole("group", { name: "Project actions" }).getByRole("button", { name: "Delete" }).click();
  const del = page.getByRole("alertdialog", { name: "Confirm delete" });
  await expect(del).toContainText("1 open plan tab has unsaved edits that will be lost.", EXPECT);
  await del.getByRole("button", { name: "Cancel" }).click();

  // narrow: the inspector drawer opens over the editor with the plan controls in it
  await page.setViewportSize({ width: 800, height: 800 });
  await page.getByRole("tab", { name: /\(plan\)/ }).click();
  const toggle = page.getByRole("button", { name: "Inspector", exact: true });
  if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
  await expect(page.getByRole("complementary", { name: "Inspector" }).getByText(/Select a wall, opening or room/)).toBeVisible(EXPECT);
});

test("render dialog is dropped when its tab goes inactive mid-render", async ({ page }) => {
  test.setTimeout(150_000);
  await generateFixture(page);
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("complementary", { name: "Inspector" }).getByRole("button", { name: "Render / screenshot…" }).click();
  const dialog = page.getByRole("dialog", { name: "Render" });
  await expect(dialog).toBeVisible(EXPECT);
  await dialog.getByRole("button", { name: "Start render" }).click();
  await page.evaluate(() => history.back()); // the modal covers the tab strip; leave through history
  await expect(dialog).toHaveCount(0, EXPECT);
  await page.evaluate(() => history.forward());
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
});

test("shell: no axe violations with a menu open or the mascot open", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(EXPECT);
  await page.getByRole("navigation", { name: "Menu" }).getByText("File", { exact: true }).click();
  await expectNoA11yViolations(page, ["target-size"]); // <details> summaries are under 24px (known)
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Mascot assistant" }).click();
  await expectNoA11yViolations(page, ["target-size"]);
});

test("menu bar: arrows move between menus, Down opens, Esc closes", async ({ page }) => {
  await page.goto("/app");
  const menu = page.getByRole("navigation", { name: "Menu" });
  const file = menu.getByText("File", { exact: true });
  await file.focus();
  await page.keyboard.press("ArrowRight");
  await expect(menu.getByText("Edit", { exact: true })).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(file).toBeFocused();
  await page.keyboard.press("End");
  await expect(menu.getByText("Help", { exact: true })).toBeFocused();
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("button", { name: "New project" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("button", { name: "Profile" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(file).toBeFocused();
  await expect(menu.getByRole("button", { name: "New project" })).toBeHidden();
  await page.keyboard.press("ArrowDown"); // Esc also closes from the menu title itself
  await expect(menu.getByRole("button", { name: "New project" })).toBeFocused();
  await file.focus();
  await page.keyboard.press("Escape");
  await expect(menu.getByRole("button", { name: "New project" })).toBeHidden();
  await expect(file).toBeFocused();
});
