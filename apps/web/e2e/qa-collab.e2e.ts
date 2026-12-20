import { expect, test } from "@playwright/test";
import { createProject, e2eEmail, generateFixture } from "./helpers";

const SLOW = { timeout: 60_000 };

test("sharing by email: grant, change role, remove; the other user sees each change", async ({ page, browser }) => {
  test.setTimeout(240_000);
  const name = `collab-${Date.now()}`;
  const id = await createProject(page, name);
  const email = e2eEmail("viewer");
  await page.goto(`/app/projects/${id}`);
  await page.getByRole("tablist", { name: "Project sections" }).getByRole("tab", { name: "Sharing" }).click();
  const sharing = page.getByRole("region", { name: "Sharing" });
  await sharing.getByLabel("Email").fill(email);
  await sharing.getByRole("button", { name: "Add" }).click();
  const role = sharing.getByLabel(`Role for ${email}`);
  await expect(role).toHaveValue("viewer", SLOW);

  const ctx = await browser.newContext({ storageState: "e2e/.auth/viewer.json" });
  const guest = await ctx.newPage();
  const yourRole = guest.locator("dl").filter({ hasText: "Your role" });
  await guest.goto(`/app/projects/${id}`);
  await expect(guest.getByRole("heading", { level: 1, name })).toBeVisible(SLOW);
  await expect(yourRole).toContainText("Viewer");
  await expect(guest.getByText("You have view-only access to this project.")).toBeVisible();
  await expect(guest.getByRole("button", { name: "Rename", exact: true })).toHaveCount(0);

  await role.selectOption("editor");
  await expect(role).toHaveValue("editor", SLOW);
  await guest.reload();
  await expect(yourRole).toContainText("Editor", SLOW);
  await expect(guest.getByRole("button", { name: "Rename", exact: true })).toBeVisible();
  await expect(guest.getByRole("tab", { name: "Sharing" })).toHaveCount(0); // only the owner shares

  await role.selectOption("viewer");
  await expect(role).toHaveValue("viewer", SLOW);
  await guest.reload();
  await expect(yourRole).toContainText("Viewer", SLOW);
  await expect(guest.getByRole("button", { name: "Rename", exact: true })).toHaveCount(0);

  await sharing.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("alertdialog", { name: "Remove access" }).getByRole("button", { name: "Remove" }).click(); // confirm
  await expect(sharing.getByText(`Removed access for ${email}.`)).toBeVisible(SLOW);
  await expect(sharing.getByLabel(`Role for ${email}`)).toHaveCount(0);
  await guest.reload();
  await expect(guest.getByText("This project could not be found.")).toBeVisible(SLOW);
  await ctx.close();
});

test("versions: restoring an older version reverts the model and lists a new version", async ({ page }) => {
  test.setTimeout(240_000);
  const id = await createProject(page, `restore-${Date.now()}`);
  await page.goto(`/app/projects/${id}`);
  const floor = page.getByRole("list", { name: "Floors" }).getByRole("listitem").first();
  const original = (await floor.locator("span").filter({ hasText: / at -?\d+ mm$/ }).first().innerText()).replace(/ at -?\d+ mm$/, "");
  await floor.getByText("More", { exact: true }).click();
  await floor.getByRole("button", { name: "Rename" }).click();
  await floor.getByRole("textbox", { name: /^New name for/ }).fill("Changed floor");
  await floor.getByRole("button", { name: "Save" }).click();
  await expect(floor).toContainText("Changed floor", SLOW);

  await page.getByRole("tablist", { name: "Project sections" }).getByRole("tab", { name: "Versions" }).click();
  const history = page.getByRole("list", { name: "Version history" });
  await expect(history.getByRole("listitem")).toHaveCount(2, SLOW);
  await expect(history.getByRole("listitem").first()).toContainText("Version 2");
  await history.getByRole("button", { name: "Restore version 1" }).click();

  await expect(history.getByRole("listitem")).toHaveCount(3, SLOW);
  const newest = history.getByRole("listitem").first();
  await expect(newest).toContainText("Version 3");
  await expect(newest).toContainText("current");
  await expect(history.getByRole("listitem").filter({ hasText: "Version 2" })).toHaveCount(1); // history is kept
  await page.getByRole("tablist", { name: "Project sections" }).getByRole("tab", { name: "Floors" }).click();
  await expect(floor).toContainText(original, SLOW);
  await expect(floor).not.toContainText("Changed floor");
  await page.reload();
  await expect(page.getByRole("list", { name: "Floors" }).getByRole("listitem").first()).toContainText(original, SLOW);
});

test("unsaved model: rename it, then delete it", async ({ page }) => {
  test.setTimeout(240_000);
  const gid = await generateFixture(page);
  await page.goto("/app");
  const item = () => page.getByRole("list", { name: "Unsaved models" }).getByRole("listitem").filter({ has: page.locator(`a[href$="/app/models/${gid}"]`) });
  await expect(item()).toBeVisible(SLOW);
  const renamed = `Renamed model ${Date.now()}`;
  await item().getByText("More", { exact: true }).click();
  await item().getByRole("button", { name: /^Rename/ }).click();
  await item().getByLabel("Model name").fill(renamed);
  await item().getByRole("button", { name: "Save name" }).click();
  await expect(item().getByRole("link", { name: renamed })).toBeVisible(SLOW);
  await page.reload();
  await expect(item().getByRole("link", { name: renamed })).toBeVisible(SLOW);

  await item().getByText("More", { exact: true }).click();
  await item().getByRole("button", { name: /^Delete/ }).click();
  await page.getByRole("button", { name: "Confirm delete" }).click();
  await expect(item()).toHaveCount(0, SLOW);
  await page.reload();
  await expect(page.getByRole("link", { name: renamed })).toHaveCount(0);
});
