import { expect, test } from "@playwright/test";
import { createProject, menuItem } from "./helpers";

const SLOW = { timeout: 60_000 };

test("share: create, copy and revoke the link from the viewer's Share popover and File > Share…; the link page has no Share button", async ({ page, browser, context }) => {
  test.setTimeout(240_000);
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const id = await createProject(page, `share-${Date.now()}`);
  await page.goto(`/app/projects/${id}/model`);
  await page.getByRole("button", { name: "Share", exact: true }).click(SLOW);
  const pop = page.getByRole("dialog", { name: "Share" });
  await expect(pop.getByText("Anyone with the link can view")).toBeVisible(SLOW);
  await pop.getByRole("button", { name: "Create link" }).click(SLOW);
  const link = pop.getByRole("textbox", { name: "Share link" });
  await expect(link).toHaveValue(/\/viewer\?project=[^&]+&share=[\w-]+$/);
  await pop.getByRole("button", { name: "Copy link" }).click();
  await expect(pop.getByRole("status")).toHaveText("Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(await link.inputValue());
  await pop.getByRole("button", { name: "Revoke" }).click();
  await expect(pop.getByRole("button", { name: "Create link" })).toBeVisible();
  await pop.getByRole("button", { name: "Create link" }).click();
  const url = await link.inputValue();
  await page.keyboard.press("Escape"); // no Done button: Esc closes it and focus returns to Share
  await expect(pop).toBeHidden();
  await expect(page.getByRole("button", { name: "Share", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Share", exact: true }).click();
  await expect(pop).toBeVisible();
  await page.mouse.click(300, 400); // a click outside closes it too
  await expect(pop).toBeHidden();

  await menuItem(page, "File", "Share…"); // the same body, in a dialog, from the menu
  const dialog = page.getByRole("dialog", { name: "Share" });
  await expect(dialog.getByRole("textbox", { name: "Share link" })).toHaveValue(url);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  const guest = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const shared = await guest.newPage();
  await shared.goto(url);
  await expect(shared.getByRole("button", { name: "Walk" })).toBeVisible(SLOW);
  await expect(shared.getByRole("button", { name: "Share", exact: true })).toHaveCount(0);
  await expect(shared.getByRole("button", { name: "Dark theme" })).toBeVisible();
  await guest.close();
});
