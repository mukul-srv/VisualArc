import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, e2eEmail, generateFixture, menuItem } from "./helpers";

// Known axe finding on the untouched dashboard and project pages: <details> summaries are under 24px (WCAG 2.5.8 target-size).
const KNOWN_SUMMARY_SIZE = ["target-size"];
const uid = () => `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

test("dashboard: owner sees projects heading", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("heading", { name: "My projects", level: 1 })).toBeVisible();
  await expectNoA11yViolations(page, KNOWN_SUMMARY_SIZE);
});

test("upload: review then accept lands in the viewer", async ({ page }) => {
  await generateFixture(page);
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
});

test("save as project, then project page for the owner", async ({ page }) => {
  const name = uid();
  await createProject(page, name);
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  for (const tab of ["Floors", "Parameters", "Versions", "Sharing"]) {
    await expect(page.getByRole("tablist", { name: "Project sections" }).getByRole("tab", { name: tab })).toBeVisible();
  }
  // one floor: the floor row opens the viewer (the toolbar no longer repeats it); Rename sits by the title, Share in the toolbar
  await expect(page.getByRole("list", { name: "Floors" }).getByRole("button", { name: "View in 3D" })).toBeVisible();
  await expect(page.getByRole("toolbar", { name: "Project actions" }).getByRole("button", { name: "Delete" })).toBeVisible(); // no More menu: Delete is the only item
  await expect(page.getByRole("button", { name: "Share" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Rename" })).toBeVisible();
  await expectNoA11yViolations(page, KNOWN_SUMMARY_SIZE);
});

test.describe("viewer role", () => {
  test.use({ storageState: "e2e/.auth/viewer.json" });

  test("sees view-only banner on a project shared with them", async ({ page, browser }) => {
    // set up with the owner: own project, shared to the viewer account through the API
    const owner = await browser.newContext({ storageState: "e2e/.auth/owner.json" });
    const ownerPage = await owner.newPage();
    const id = await createProject(ownerPage, uid());
    const res = await owner.request.put(`/api/v1/projects/${id}/access`, { data: { email: e2eEmail("viewer"), role: "viewer" } });
    expect(res.ok()).toBeTruthy();
    await owner.close();

    await page.goto(`/projects/${id}`);
    await expect(page).not.toHaveURL(/\/login/);
    await expect(page.getByText("You have view-only access to this project.")).toBeVisible();
    await expect(page.getByRole("tab", { name: "Sharing" })).toHaveCount(0);
    await expectNoA11yViolations(page, KNOWN_SUMMARY_SIZE);
  });
});

test("profile: heading, display name, log out", async ({ page }) => {
  await page.goto("/profile");
  await expect(page.getByRole("heading", { name: "Profile", level: 1 })).toBeVisible();
  await expect(page.getByLabel("Display name")).toBeVisible();
  await expect(page.getByRole("button", { name: "Log out" })).toBeVisible();
  await expectNoA11yViolations(page);
});

test.describe("unauthenticated", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("login: form fields and error on empty submit", async ({ page }) => {
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Log in", level: 1 })).toBeVisible();
    await expect(page.getByLabel("Email")).toBeVisible();
    await expect(page.getByLabel("Password", { exact: true })).toBeVisible();
    await expectNoA11yViolations(page);
    await page.getByRole("button", { name: "Log in" }).click();
    // the inputs are `required`: native validation blocks submit (the app shows no alert of its own)
    await expect(page.getByLabel("Email")).toHaveJSProperty("validity.valueMissing", true);
    await expect(page).toHaveURL(/\/login/);
  });
});

test("shell: landmarks, tabs keep-alive, menu navigation, redirects", async ({ page }) => {
  await page.goto("/app");
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("banner")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Activity bar" })).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Explorer" })).toBeVisible();
  await expect(page.getByRole("contentinfo")).toBeVisible();
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "My projects", level: 1 })).toBeVisible();

  await menuItem(page, "File", "Profile");
  await expect(page).toHaveURL(/\/app\/profile$/);
  await expect(page.getByRole("tab", { name: "Profile", selected: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Welcome" })).toBeVisible(); // the first tab stays open

  await page.getByRole("tab", { name: "Welcome" }).click();
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("heading", { name: "My projects", level: 1 })).toBeVisible();

  await page.reload(); // open tabs restore
  await expect(page.getByRole("tab", { name: "Profile" })).toBeVisible();
  await page.getByRole("button", { name: "Close Profile" }).click();
  await expect(page.getByRole("tab", { name: "Profile" })).toHaveCount(0);

  await page.goto("/profile");
  await expect(page).toHaveURL(/\/app\/profile$/);
  await page.goto("/new?project=abc");
  await expect(page).toHaveURL(/\/app\/new\?project=abc$/);

  const sep = page.getByRole("separator", { name: "Resize sidebar" });
  const before = Number(await sep.getAttribute("aria-valuenow"));
  await sep.focus();
  await page.keyboard.press("ArrowRight");
  await expect(sep).toHaveAttribute("aria-valuenow", String(before + 16));
});

test("explorer and tabs: floor plan edit marks the tab, 3D and back keep it, close confirms, reload restores", async ({ page }) => {
  test.setTimeout(120_000); // generating the fixture project takes a while on slow runners
  const name = uid();
  await createProject(page, name);
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await tree.getByRole("treeitem", { name }).click(); // expands the project and opens its tab
  await tree.getByRole("treeitem", { level: 3, expanded: false }).first().click(); // the first floor
  await tree.getByRole("treeitem", { name: "2D plan" }).click();
  await expect(page).toHaveURL(/\/plan\//);
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Add wall", exact: true }).click();
  await canvas.click({ position: { x: 60, y: 60 } });
  await canvas.click({ position: { x: 200, y: 60 } });
  await expect(page.getByRole("tab", { name: /\(plan\).*unsaved changes/ })).toBeVisible();
  await expect(page.getByRole("tab", { name: `${name} / ` })).toBeVisible(); // titled with the project and floor names
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await expect(inspector.getByText(/Select a wall, opening or room/)).toBeVisible(); // plan side controls live in the shell inspector

  await tree.getByRole("treeitem", { name: "3D model" }).click();
  await expect(page).toHaveURL(/\/model/, { timeout: 30_000 }); // first visit compiles the route in dev
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
  await expect(inspector.getByRole("button", { name: "Render / screenshot…" })).toBeVisible(); // the inspector follows the active tab
  await expect(inspector.getByText(/Select a wall, opening or room/)).toHaveCount(0);
  await page.getByRole("tab", { name: /\(plan\)/ }).click();
  await expect(page.getByRole("button", { name: /^Save \(1 change\)/ })).toBeVisible(); // the edit survived the switch
  await expect(inspector.getByText(/Select a wall, opening or room/)).toBeVisible();
  await expect(inspector.getByRole("button", { name: "Render / screenshot…" })).toHaveCount(0);

  await page.getByRole("button", { name: /^Close .*\(plan\)/ }).click();
  const dialog = page.getByRole("alertdialog", { name: "Confirm close" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("tab", { name: /\(plan\)/ })).toBeVisible();
  await page.getByRole("button", { name: /^Close .*\(plan\)/ }).click();
  await page.getByRole("alertdialog", { name: "Confirm close" }).getByRole("button", { name: "Discard changes and close" }).click();
  await expect(page.getByRole("tab", { name: /\(plan\)/ })).toHaveCount(0);

  await page.reload(); // open tabs restore
  await expect(page.getByRole("tab", { name: /\(3D\)/ })).toBeVisible();
  await expect(page.getByRole("tab", { name, exact: true })).toBeVisible();
});

test("panel: a blocked plan save lists its issues and the failed job, and the status bar returns to Ready", async ({ page }) => {
  test.setTimeout(120_000);
  const name = uid();
  await createProject(page, name);
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await tree.getByRole("treeitem", { name }).click();
  await tree.getByRole("treeitem", { level: 3, expanded: false }).first().click();
  await tree.getByRole("treeitem", { name: "2D plan" }).first().click();
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Add wall", exact: true }).click();
  await page.getByLabel("New wall thickness").fill("1000"); // thicker than any wall the engine pairs: it cannot be built
  await canvas.click({ position: { x: 60, y: 60 } });
  await canvas.click({ position: { x: 200, y: 60 } });
  await page.getByRole("button", { name: /^Save \(1 change\)/ }).click();
  await expect(page.getByText("Nothing was saved:")).toBeVisible({ timeout: 90_000 }); // an unbuildable wall blocks the save
  await expect(page.getByRole("alert").filter({ hasText: "Nothing was saved:" })).toContainText("Wall cannot be built as drawn");

  await menuItem(page, "View", "Toggle panel");
  await expect(page.getByRole("tab", { name: /^Issues \(\d+\)/ })).toBeVisible(); // the active tab's issues
  await page.getByRole("tab", { name: "Jobs" }).click();
  await expect(page.getByRole("list", { name: "Jobs" }).getByText(/^Save plan edits: Failed/)).toBeVisible();
  await expect(page.getByRole("contentinfo").getByRole("status")).toHaveText("Ready");
});

test("explorer: tree keys, unsaved models and tab arrows", async ({ page }) => {
  await page.goto("/app"); // opens the Welcome tab first
  const gid = await generateFixture(page);
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await expect(tree.getByRole("treeitem", { name: "Unsaved models" })).toBeVisible();
  await tree.getByRole("treeitem", { name: "Projects" }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(tree.getByRole("treeitem", { name: "Projects" })).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("ArrowRight");
  await expect(tree.getByRole("treeitem", { name: "Projects" })).toHaveAttribute("aria-expanded", "true");
  await page.getByRole("tab", { name: `Model ${gid.slice(0, 8)}` }).focus();
  await page.keyboard.press("Home");
  await expect(page.getByRole("tab", { name: /^Welcome/ })).toHaveAttribute("aria-selected", "true");
});

test("command palette: opens with both shortcuts, runs a command, Esc closes and returns focus", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible();
  const palette = page.getByRole("dialog", { name: "Command palette" });
  const search = palette.getByRole("combobox", { name: "Search commands" });

  // the shortcut listener attaches on hydration, which a loaded CI runner can delay: retry the press until it opens
  await expect(async () => {
    await page.keyboard.press("Control+K");
    await expect(search).toBeFocused({ timeout: 2_000 });
  }).toPass({ timeout: 30_000 });
  await page.keyboard.press("Escape");
  await expect(palette).toHaveCount(0);

  await page.keyboard.press("Control+Shift+P");
  await expect(palette).toBeVisible();
  await search.fill("profile");
  await expect(palette.getByRole("option")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await expect(palette).toHaveCount(0);
  await expect(page).toHaveURL(/\/app\/profile$/);

  await page.keyboard.press("Control+K"); // arrows move the selection, Edit commands need a plan tab
  await search.fill("undo");
  await expect(palette.getByRole("option")).toHaveCount(0);
  await search.fill("toggle");
  await page.keyboard.press("ArrowDown");
  await expect(palette.getByRole("option", { selected: true })).toContainText("Toggle panel");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("tab", { name: "Issues" })).toBeVisible();
  await page.keyboard.press("Control+J"); // shortcut toggles it again
  await expect(page.getByRole("tab", { name: "Issues" })).toHaveCount(0);
});

test("palette: self-run command reopens it fresh; Ctrl+K and Ctrl+Shift+P are one entry", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible();
  const palette = page.getByRole("dialog", { name: "Command palette" });
  const search = palette.getByRole("combobox", { name: "Search commands" });
  await page.keyboard.press("Control+K");
  await search.fill("palette");
  await expect(palette.getByRole("option")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await expect(search).toHaveValue("");
  await expect(search).toBeFocused();
  await search.fill("all commands");
  await expect(palette.getByRole("option")).toHaveCount(0);
});

test("mascot: opens, traps focus, Esc returns focus, runs a command by navigating", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible();
  const button = page.getByRole("button", { name: "Mascot assistant" });
  const popover = page.getByRole("dialog", { name: "Mascot assistant" });
  await expect(button).toHaveAttribute("aria-expanded", "false");
  await button.click();
  await expect(button).toHaveAttribute("aria-expanded", "true");
  const input = popover.getByRole("combobox", { name: "Ask for a command" });
  await expect(input).toBeFocused();
  await page.keyboard.press("Tab"); // focus stays inside the popover
  await expect(input).toBeFocused();
  await page.keyboard.press("ArrowUp"); // from nothing active to the last row
  await expect(popover.getByRole("option").last()).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("ArrowDown");
  await expect(popover.getByRole("option").first()).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Escape");
  await expect(popover).toHaveCount(0);
  await expect(button).toBeFocused();

  await button.click();
  await page.keyboard.press("Enter"); // empty query runs nothing
  await expect(popover).toBeVisible();
  await expect(page).toHaveURL(/\/app$/);
  await page.getByRole("heading").first().click(); // outside click closes without taking focus back (E-6)
  await expect(popover).toHaveCount(0);
  await expect(button).not.toBeFocused();

  await button.click();
  await popover.getByRole("combobox", { name: "Ask for a command" }).fill("profile");
  await popover.getByRole("option", { name: "File: Profile" }).click();
  await expect(popover).toHaveCount(0);
  await expect(button).toBeFocused();
  await expect(page).toHaveURL(/\/app\/profile$/);
});
