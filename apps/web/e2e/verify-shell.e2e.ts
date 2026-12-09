import { expect, test } from "@playwright/test";
import { createProject, openDock } from "./helpers";

// Checkpoint-1 checklist steps 7-9 (steps 1-6 are the shell journeys in journeys.e2e.ts).
test("share link stays standalone, old project URL redirects, narrow sidebar is a drawer", async ({ page, browser }) => {
  test.setTimeout(120_000); // generating the fixture project takes a while on slow runners
  const id = await createProject(page, `verify-${Date.now()}`);

  // 8. old URL redirects into the shell
  await page.goto(`/projects/${id}`);
  await expect(page).toHaveURL((url) => url.pathname === `/app/projects/${id}`);

  // 7. share link opens standalone, signed out, no shell
  await page.getByRole("tab", { name: "Sharing" }).click();
  await page.getByRole("button", { name: "Create read-only link" }).click();
  const link = await page.getByLabel("Share link").inputValue();
  const anon = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const guest = await anon.newPage();
  await guest.goto(link);
  await expect(guest).toHaveURL(/\/viewer\?/);
  await expect(guest.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
  await openDock(guest, "Tools");
  await expect(guest.getByRole("button", { name: "Render / screenshot…" })).toBeVisible(); // the same actions, one menu away, without the shell
  await expect(guest.getByRole("navigation", { name: "Activity bar" })).toHaveCount(0);
  await expect(guest.getByRole("complementary", { name: "Explorer" })).toHaveCount(0);
  await anon.close();

  // 9. narrow: drawer starts closed, opens over content, closes again
  await page.setViewportSize({ width: 800, height: 800 });
  await page.goto("/app");
  const toggle = page.getByRole("button", { name: "Explorer", exact: true });
  await expect(page.getByRole("complementary", { name: "Explorer" })).toHaveCount(0);
  await toggle.click();
  const drawer = page.getByRole("complementary", { name: "Explorer" });
  await expect(drawer).toBeVisible();
  await toggle.click();
  await expect(drawer).toHaveCount(0);
  const inspector = page.getByRole("button", { name: "Inspector", exact: true });
  await expect(inspector).toHaveAttribute("aria-expanded", "false"); // the inspector drawer starts closed too
  await inspector.click();
  await expect(inspector).toHaveAttribute("aria-expanded", "true");
});
