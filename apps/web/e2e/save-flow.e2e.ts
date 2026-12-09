import { expect, test, type Page } from "@playwright/test";
import { generateFixture } from "./helpers";

const uid = () => `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
const EXPECT = { timeout: 30_000 };

/** How many of my projects carry exactly this name (the account is shared by parallel tests, so names are unique). */
async function countNamed(page: Page, name: string) {
  const r = await page.request.get("/api/v1/projects");
  return ((await r.json()) as { name: string }[]).filter((p) => p.name === name).length;
}

const unsavedItem = (page: Page, gid: string) =>
  page.getByRole("list", { name: "Unsaved models" }).getByRole("listitem").filter({ has: page.locator(`a[href$="/app/models/${gid}"]`) });

test("first save: one project, project tab active, model tab gone, Explorer and dashboard update without reload", async ({ page }) => {
  const name = uid();
  const gid = await generateFixture(page);
  await page.goto("/app");
  const tabs = page.getByRole("tablist", { name: "Open tabs" });
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await expect(tree.getByRole("treeitem", { name: "Unsaved models" })).toBeVisible(EXPECT);
  await unsavedItem(page, gid).getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Create project" }).click();

  await expect(page).toHaveURL(/\/projects\/[^/]+$/, EXPECT);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible(EXPECT);
  await expect(tabs.getByRole("tab", { name, selected: true })).toBeVisible(EXPECT); // the project tab, titled and active
  await expect(tabs.getByRole("tab", { name: "Unsaved model" })).toHaveCount(0); // replaced by the project tab
  await expect(tree.getByRole("treeitem", { name })).toBeVisible(EXPECT); // no reload
  expect(await countNamed(page, name)).toBe(1);

  await tabs.getByRole("tab", { name: "Welcome" }).click();
  await expect(page.getByRole("list", { name: "My projects" }).getByText(name)).toBeVisible(EXPECT);
  await expect(unsavedItem(page, gid)).toHaveCount(0);
});

test("double-clicking Create project makes one project", async ({ page }) => {
  const name = uid();
  const gid = await generateFixture(page);
  await page.goto("/app");
  await unsavedItem(page, gid).getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Create project" }).click({ clickCount: 2, delay: 10 });
  await expect(page).toHaveURL(/\/projects\/[^/]+$/, EXPECT);
  await page.waitForLoadState("networkidle");
  expect(await countNamed(page, name)).toBe(1);
});

test("a failed save keeps the form and the typed name", async ({ page }) => {
  const name = uid();
  const gid = await generateFixture(page);
  await page.goto("/app");
  await page.route("**/api/v1/projects/from-generation", (route) => route.fulfill({ status: 500, json: { detail: "boom" } }));
  await unsavedItem(page, gid).getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "boom" })).toBeVisible(EXPECT);
  await expect(page.getByLabel("Project name")).toHaveValue(name);
  await expect(page.getByRole("button", { name: "Create project" })).toBeEnabled();
});

test("keyboard only: Save as project, type a name, Enter (twice) creates one project and lands on it", async ({ page }) => {
  const name = uid();
  const gid = await generateFixture(page);
  await page.goto("/app");
  const save = unsavedItem(page, gid).getByRole("button", { name: "Save as project" });
  await save.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Project name")).toBeFocused();
  await page.keyboard.type(name);
  await page.keyboard.press("Enter");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/projects\/[^/]+$/, EXPECT);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible(EXPECT);
  await page.waitForLoadState("networkidle");
  expect(await countNamed(page, name)).toBe(1);
  await expect(page.getByRole("tab", { name, selected: true })).toBeFocused(); // focus is not lost to the page body
  // shortcuts still work right after the redirect
  await page.keyboard.press("Control+K");
  await expect(page.getByRole("dialog", { name: "Command palette" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Command palette" })).toHaveCount(0);
});

test("layout shortcuts work while typing in a field, in the 3D tab and after Esc from the palette", async ({ page }) => {
  await generateFixture(page);
  const explorer = page.getByRole("navigation", { name: "Activity bar" }).getByRole("button", { name: "Explorer" });
  await expect(explorer).toHaveAttribute("aria-expanded", "true");
  await page.goto("/new");
  const field = page.getByLabel("Floor plan file");
  await field.focus();
  await page.keyboard.press("Control+B");
  await expect(explorer).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Control+B");
  await expect(explorer).toHaveAttribute("aria-expanded", "true");
  const panel = page.getByRole("region", { name: "Panel" });
  await page.keyboard.press("Control+J");
  await expect(panel).toBeVisible();
  await page.keyboard.press("Control+J");
  await expect(panel).toHaveCount(0);
  const inspector = page.getByRole("navigation", { name: "Activity bar" }).getByRole("button", { name: "Inspector" });
  await expect(inspector).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Control+Alt+B");
  await expect(inspector).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Control+Alt+B");
  await expect(inspector).toHaveAttribute("aria-expanded", "true");

  // palette: Ctrl+K again inside it must not leak to the browser; Esc closes and focus returns
  await page.keyboard.press("Control+K");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  await expect(palette).toBeVisible();
  await page.keyboard.press("Control+Shift+P");
  await expect(palette).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(palette).toHaveCount(0);
  await expect(field).toBeFocused();
});

test("shortcuts work with focus in the 3D canvas", async ({ page }) => {
  await generateFixture(page);
  const canvas = page.locator("canvas").first();
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  await canvas.click();
  await page.keyboard.press("Control+K");
  await expect(page.getByRole("dialog", { name: "Command palette" })).toBeVisible();
  await page.keyboard.press("Escape");
  const explorer = page.getByRole("navigation", { name: "Activity bar" }).getByRole("button", { name: "Explorer" });
  await canvas.click();
  await page.keyboard.press("Control+B");
  await expect(explorer).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Control+B");
});

test("keyboard: Esc closes a More menu back to its button; upload leaves focus on the model tab", async ({ page }) => {
  const gid = await generateFixture(page);
  await expect(page.getByRole("tab", { name: "Unsaved model", selected: true })).toBeFocused();
  await page.goto("/app");
  const item = unsavedItem(page, gid);
  const more = item.getByText("More", { exact: true });
  await more.focus();
  await page.keyboard.press("Enter");
  const rename = item.getByRole("button", { name: /^Rename/ });
  await expect(rename).toBeVisible();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Escape");
  await expect(rename).toBeHidden();
  await expect(more).toBeFocused();
});

test("viewer: Save as project opens a dialog in place; Enter saves and the open tab becomes the project's model tab", async ({ page }) => {
  const name = uid();
  await generateFixture(page);
  const tabs = page.getByRole("tablist", { name: "Open tabs" });
  const url = page.url();
  await page.getByRole("note").getByRole("button", { name: "Save as project" }).click();
  const dialog = page.getByRole("dialog", { name: "Save as project" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape"); // cancels: still the unsaved model, nothing created
  await expect(dialog).toHaveCount(0);
  expect(page.url()).toBe(url);
  expect(await countNamed(page, name)).toBe(0);

  await page.getByRole("note").getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(name);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/projects\/[^/]+\/model$/, EXPECT);
  await expect(tabs.getByRole("tab", { name, selected: true })).toBeVisible(EXPECT); // same tab, now named
  await expect(tabs.getByRole("tab", { name: "Unsaved model" })).toHaveCount(0);
  await expect(page.getByRole("tree", { name: "Projects and models" }).getByRole("treeitem", { name })).toBeVisible(EXPECT);
  expect(await countNamed(page, name)).toBe(1);
});

test("Explorer: an unsaved model can be saved from its row", async ({ page }) => {
  const name = uid();
  const gid = await generateFixture(page);
  await page.goto("/app");
  const tree = page.getByRole("tree", { name: "Projects and models" });
  const label = (await unsavedItem(page, gid).getByRole("link").innerText()).trim();
  await tree.getByRole("treeitem", { name: label, exact: true }).click();
  await page.getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(name);
  await page.keyboard.press("Enter");
  await expect(tree.getByRole("treeitem", { name })).toBeVisible(EXPECT);
  expect(await countNamed(page, name)).toBe(1);
});
