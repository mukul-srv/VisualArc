import { expect, test } from "@playwright/test";
import { createProject, menuItem } from "./helpers";

const SLOW = { timeout: 60_000 };

test("share: create, copy and revoke the link from the model viewer and File > Share…; the link page has no Share button", async ({ page, browser }) => {
  test.setTimeout(240_000);
  const id = await createProject(page, `share-${Date.now()}`);
  await page.goto(`/app/projects/${id}/model`);
  await page.getByRole("button", { name: "Share", exact: true }).click(SLOW);
  const dialog = page.getByRole("dialog", { name: "Share" });
  await page.mouse.move(0, 0); // the dialog opens under the pointer: its ? hint would open over the button
  await dialog.getByRole("button", { name: "Create link (can view)" }).click(SLOW);
  const link = dialog.getByRole("textbox", { name: "Share link" });
  await expect(link).toHaveValue(/\/viewer\?project=[^&]+&share=[\w-]+$/);
  await dialog.getByRole("button", { name: "Revoke" }).click();
  await expect(dialog.getByRole("button", { name: "Create link (can view)" })).toBeVisible();
  await dialog.getByRole("button", { name: "Create link (can view)" }).click();
  const url = await link.inputValue();
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toBeHidden();

  await menuItem(page, "File", "Share…"); // same dialog from the menu
  await expect(page.getByRole("dialog", { name: "Share" }).getByRole("textbox", { name: "Share link" })).toHaveValue(url);

  const guest = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const shared = await guest.newPage();
  await shared.goto(url);
  await expect(shared.getByRole("button", { name: "Walk" })).toBeVisible(SLOW);
  await expect(shared.getByRole("button", { name: "Share", exact: true })).toHaveCount(0);
  await expect(shared.getByRole("button", { name: /^Theme:/ })).toBeVisible();
  await guest.close();
});
