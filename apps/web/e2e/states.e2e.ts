import path from "node:path";
import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, generateFixture, viewerReady } from "./helpers";

const KNOWN_SUMMARY_SIZE = ["target-size"]; // <details> summaries under 24px, see journeys.e2e.ts

test("404: page not found with a way back", async ({ page }) => {
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { name: "Oops, wrong address.", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to projects" })).toBeVisible();
  await expectNoA11yViolations(page);
});

test("project page: owner Share button opens the Share dialog", async ({ page }) => {
  await createProject(page, `e2e-${Date.now()}`);
  await page.getByRole("toolbar", { name: "Project actions" }).getByRole("button", { name: "Share" }).click();
  await expect(page.getByRole("dialog", { name: "Share" })).toBeVisible();
  await expectNoA11yViolations(page, KNOWN_SUMMARY_SIZE);
});

test("viewer: standalone generation offers Save as project in place", async ({ page }) => {
  await generateFixture(page);
  await expect(page.getByRole("note").getByRole("button", { name: "Save as project" })).toBeVisible();
});

test("dashboard: project list failure shows an alert and Try again recovers", async ({ page }) => {
  let fail = true;
  await page.route(/\/api\/v1\/projects(\?.*)?$/, (route) => (fail && route.request().method() === "GET" ? route.abort() : route.continue()));
  await page.goto("/app");
  await expect(page.getByRole("alert").filter({ hasText: "Could not load your projects." })).toBeVisible();
  fail = false;
  await page.getByRole("button", { name: "Try again" }).first().click();
  await expect(page.getByRole("alert").filter({ hasText: "Could not load your projects." })).toHaveCount(0);
});

test("signed in: /login redirects to next or the dashboard", async ({ page }) => {
  await page.goto("/login");
  await expect(page).not.toHaveURL(/\/login/);
  await page.goto("/login?next=%2Fprofile");
  await expect(page).toHaveURL(/\/profile$/);
});

test("document titles name the page and the product", async ({ page }) => {
  for (const [path, title] of [["/app", "My projects | Edifeye"], ["/new", "New project | Edifeye"], ["/profile", "Profile | Edifeye"]]) {
    await page.goto(path);
    await expect(page).toHaveTitle(title);
  }
});

test.describe("signed out titles", () => {
  test.use({ storageState: { cookies: [], origins: [] } });
  test("login and register titles", async ({ page }) => {
    await page.goto("/login");
    await expect(page).toHaveTitle("Log in | Edifeye");
    await page.goto("/register");
    await expect(page).toHaveTitle("Create account | Edifeye");
  });
});

test("viewer: one level-1 heading", async ({ page }) => {
  await generateFixture(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
});

test("viewer: unknown model shows a plain not-found with a way back", async ({ page }) => {
  await page.goto("/viewer?generation=bogus");
  await expect(page.getByRole("heading", { name: "This model could not be found." })).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to projects" })).toBeVisible();
  await expect(page.getByText("Rooms")).toHaveCount(0);
});

test("project page: unknown project is not found, without a pointless retry", async ({ page }) => {
  await page.goto(`/projects/${"0".repeat(32)}`);
  await expect(page.getByText("This project could not be found.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Back to projects" })).toBeVisible();
});

test("add floor: unknown project is not found", async ({ page }) => {
  await page.goto(`/new?project=${"0".repeat(32)}`);
  await expect(page.getByText("This project could not be found.")).toBeVisible();
});

test.describe("register rule", () => {
  test.use({ storageState: { cookies: [], origins: [] } });
  test("register states the password rule", async ({ page }) => {
    await page.goto("/register");
    await expect(page.getByRole("tooltip").filter({ hasText: "At least 10 characters." })).toBeAttached(); // behind the "?"
    await expectNoA11yViolations(page);
  });
});

test("viewer: a model that fails to load gives its reason, not 'not found'", async ({ page }) => {
  await page.goto("/viewer?model=no_such_model");
  await expect(page.getByRole("heading", { name: /^This model could not be shown:/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to projects" })).toBeVisible();
});

test("upload: plain heading and button names; floor name is visible before the check when adding a floor", async ({ page }) => {
  await page.goto("/new");
  await expect(page.getByRole("heading", { name: "Turn a floor plan into a 3D model", level: 1 })).toBeVisible();
  const id = await createProject(page, `e2e-${Date.now()}`);
  await page.goto(`/new?project=${id}`);
  await page.getByLabel("Floor plan file").setInputFiles(path.resolve(__dirname, "../../../fixtures/input/fixture_a.dxf"));
  await expect(page.getByRole("button", { name: "Check my plan" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("textbox", { name: "Floor name" })).toBeVisible();
  await expect(page.getByText("Project id (existing) or name (new)")).toHaveCount(0);
  await expect(page.getByText("More options")).toBeVisible();
});

test("project page: Rename is visible by the title; Share moves focus into the Share dialog", async ({ page }) => {
  await createProject(page, `e2e-${Date.now()}`);
  await expect(page.getByRole("button", { name: "Rename" })).toBeVisible();
  await page.getByRole("toolbar", { name: "Project actions" }).getByRole("button", { name: "Share" }).click();
  await expect(page.getByRole("dialog", { name: "Share" })).toBeFocused();
});

test("dashboard: an unsaved model is listed under Unsaved models", async ({ page }) => {
  await generateFixture(page);
  await page.goto("/app");
  await expect(page.getByRole("heading", { name: "Unsaved models" })).toBeVisible();
  await expect(page.getByText("Save one to keep it and share it.")).toBeVisible();
  await expect(page.getByRole("list", { name: "Unsaved models" }).getByRole("button", { name: "Save as project" }).first()).toBeVisible();
});

test("viewer: plain title and hint, lighting folded away", async ({ page }) => {
  await generateFixture(page);
  await expect(page.getByTestId("viewer-name")).toHaveText("Unsaved model");
  await viewerReady(page).click({ timeout: 60_000 }); // the size and the by-rule notes sit behind the info button, not in the page
  const info = page.getByRole("dialog", { name: "Model info" });
  await expect(info).toContainText(/\d+\.\d\d m x \d+\.\d\d m, \d+\.\d\d m tall/);
  await expect(info).toContainText("Drag to look around. Walk: W A S D to move");
  await page.keyboard.press("Escape");
  await expect(info).toBeHidden();
  await expect(page.getByText("Lighting and sun")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save as project" })).toBeVisible();
});

test("review opens as a dialog; Esc returns to the form with the values kept", async ({ page }) => {
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(path.resolve(__dirname, "../../../fixtures/input/fixture_a.dxf"));
  await page.getByText("More options").click();
  await page.getByLabel("commercial").check();
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Review before saving" });
  await expect(dialog).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("heading", { name: "Review before saving" })).toBeFocused();
  await expect(dialog.getByRole("button", { name: "Create 3D model" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.getByLabel("commercial")).toBeChecked();
  await expect(page.getByRole("button", { name: "Show review" })).toBeFocused();
  await page.getByRole("button", { name: "Show review" }).click();
  await expect(page.getByRole("dialog", { name: "Review before saving" })).toBeVisible();
  await page.getByRole("button", { name: "Back to settings" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("project Delete: plain button for the owner, confirm is a dialog (cancel keeps, confirm deletes)", async ({ page }) => {
  const name = `e2e-${Date.now()}`;
  await createProject(page, name);
  const del = page.getByRole("toolbar", { name: "Project actions" }).getByRole("button", { name: "Delete" });
  await expect(del).toBeVisible();
  await del.click();
  const dialog = page.getByRole("alertdialog", { name: "Confirm delete" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await del.click();
  await page.getByRole("alertdialog", { name: "Confirm delete" }).getByRole("button", { name: "Confirm delete" }).click();
  await expect(page).toHaveURL(/\/app\?deleted=1/);
  await expect(page.getByText("Project deleted.")).toBeVisible();
});
