import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject } from "./helpers";

const SLOW = { timeout: 60_000 };

test("star a project from the keyboard, see it in Recent, and find its floors and rooms", async ({ page }) => {
  test.setTimeout(240_000);
  const name = `find-${Date.now()}`;
  const id = await createProject(page, name);
  const explorer = page.getByRole("complementary", { name: "Explorer" });
  const starredList = explorer.getByRole("region", { name: "Starred" });
  await expect(explorer.getByRole("region", { name: "Recent" }).getByRole("button", { name })).toBeVisible(SLOW);

  await explorer.getByRole("tree", { name: "Projects and models" }).getByRole("treeitem", { name }).click();
  const star = explorer.getByRole("button", { name: `Star ${name}` });
  await expect(star).toHaveAttribute("aria-pressed", "false");
  await star.press("Enter");
  await expect(star).toHaveAttribute("aria-pressed", "true");
  await expect(starredList.getByRole("button", { name })).toBeVisible();
  await page.reload();
  await expect(starredList.getByRole("button", { name })).toBeVisible(SLOW);
  await expectNoA11yViolations(page);

  await page.keyboard.press("Control+Shift+F");
  const dialog = page.getByRole("dialog", { name: "Search" });
  const box = dialog.getByRole("combobox");
  await box.fill(name);
  await expect(dialog.getByRole("option", { name: `Project: ${name}` })).toHaveAttribute("aria-selected", "true", SLOW);
  await expect(dialog.getByRole("option", { name: /^Floor: / })).toBeVisible(SLOW);
  const room = dialog.getByRole("option", { name: /^Room: / }).first();
  await expect(room).toBeVisible(SLOW);
  await page.setViewportSize({ width: 400, height: 800 });
  await expectNoA11yViolations(page);
  await expect(box).toBeInViewport();
  await room.click();
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL((url) => url.pathname === `/app/projects/${id}/model` && url.searchParams.has("floor"), SLOW);

  await page.keyboard.press("Control+Shift+F");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});
