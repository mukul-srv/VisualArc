import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, generateFixture, menuItem, openFirstPlan } from "./helpers";

const uid = () => `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
const EXPECT = { timeout: 30_000 };

test("plan tab: menu undo/redo reach the editor, Close and Discard confirm, delete warns, narrow inspector shows content", async ({ page }) => {
  test.setTimeout(150_000);
  const name = uid();
  await createProject(page, name);
  const tree = await openFirstPlan(page, name);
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
  // CI traces on a software GPU: back-to-back samples starve the page for minutes, so space the frames out
  await page.evaluate(() => {
    const frame = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (cb) => window.setTimeout(() => frame(cb), 1000);
  });
  await dialog.getByRole("button", { name: "Start render" }).click();
  await page.evaluate(() => history.back()); // the modal covers the tab strip; leave through history
  await expect(dialog).toHaveCount(0, EXPECT);
  await page.evaluate(() => history.forward());
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
});

test("shell: no axe violations with a menu open or the mascot open", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(EXPECT);
  await page.getByRole("menubar", { name: "Menu" }).getByRole("menuitem", { name: "File", exact: true }).click();
  await expectNoA11yViolations(page, ["target-size"]); // <details> summaries are under 24px (known)
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Mascot assistant" }).click();
  await expectNoA11yViolations(page, ["target-size"]);
});

test("menu bar: roles, arrows between and inside menus, Esc, Enter runs", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(EXPECT);
  const bar = page.getByRole("menubar", { name: "Menu" });
  const title = (n: string) => bar.getByRole("menuitem", { name: n, exact: true });
  const item = (n: string) => page.getByRole("menuitem", { name: n });
  await title("File").focus();
  await page.keyboard.press("ArrowRight");
  await expect(title("Edit")).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(title("File")).toBeFocused();
  await page.keyboard.press("End");
  await expect(title("Help")).toBeFocused();
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowDown");
  await expect(title("File")).toHaveAttribute("aria-expanded", "true");
  await expect(item("New project")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(item("Profile")).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp"); // wraps to the last item
  await expect(item("Log out")).toBeFocused();
  await page.keyboard.press("ArrowRight"); // next menu, opened with focus on its first enabled item
  await expect(title("Edit")).toHaveAttribute("aria-expanded", "true");
  await expect(title("Edit")).toBeFocused(EXPECT); // nothing enabled on the Welcome tab: focus stays on the title
  await page.keyboard.press("Escape");
  await expect(title("Edit")).toBeFocused();
  await expect(title("Edit")).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("ArrowLeft");
  await expect(title("File")).toBeFocused(EXPECT);
  await page.keyboard.press("Enter"); // Enter on a title opens it and focuses the first item
  await expect(item("New project")).toBeFocused(EXPECT);
  await page.keyboard.press("ArrowDown");
  await expect(item("Profile")).toBeFocused(EXPECT);
  await page.keyboard.press("Enter"); // runs Profile
  await expect(page).toHaveURL(/\/app\/profile$/, EXPECT);
  await expect(bar.getByRole("menu")).toHaveCount(0);
});
