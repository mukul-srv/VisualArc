import { expect, test, type Locator, type Page } from "@playwright/test";
import { createProject } from "./helpers";

// The room tour and saved viewpoints: owner on a desktop, then the same project through a read-only link.
const loaded = (page: Page) => expect(page.getByRole("heading", { level: 1, name: /m tall$/ })).toBeVisible({ timeout: 90_000 });

test("a tour starts, pauses and stops; views are saved, visited and deleted", async ({ page, browser }) => {
  test.setTimeout(300_000);
  const id = await createProject(page, `tour-${Date.now()}`, "fixture_openings.dxf"); // rooms joined by doors
  await page.goto(`/viewer?project=${id}`);
  await loaded(page);
  const walk = page.getByRole("button", { name: "Walk", exact: true });
  const tour = page.getByRole("group", { name: "Room tour" });
  const status = tour.getByRole("status");

  await tour.getByRole("button", { name: "Start tour" }).click();
  await expect(walk).toHaveAttribute("aria-pressed", "true");
  await expect(status).toHaveText("Touring");
  await tour.getByRole("button", { name: "Pause tour" }).click();
  await expect(status).toHaveText("Tour paused");
  await tour.getByRole("button", { name: "Resume tour" }).press("Enter"); // pressing a button is not manual walking
  await expect(status).toHaveText("Touring");
  await page.keyboard.press("w");
  await expect(status).toHaveText("Tour paused");
  await tour.getByRole("button", { name: "Stop tour" }).click();
  await expect(tour.getByRole("button", { name: "Start tour" })).toBeVisible();
  await expect(walk).toHaveAttribute("aria-pressed", "true");

  await page.getByText("Saved views (0)").click();
  await page.getByLabel("View name").fill("Sofa wall"); // its w, a and e must be typed, not walked
  await page.getByRole("button", { name: "Save view" }).click();
  await expect(page.getByText("Saved views (1)")).toBeVisible();
  await expect(page.getByLabel("View name")).toHaveValue("");

  await page.getByRole("button", { name: "Exit walk" }).click();
  await expect(walk).toHaveAttribute("aria-pressed", "false");
  await page.getByRole("button", { name: "Go to Sofa wall" }).click();
  await expect(walk).toHaveAttribute("aria-pressed", "true");

  // a read-only link lists and visits, nothing more; with reduced motion the tour jumps room by room
  await page.goto(`/projects/${id}`);
  await page.getByRole("tab", { name: "Sharing" }).click();
  await page.getByRole("button", { name: "Create read-only link" }).click();
  const link = new URL(await page.getByLabel("Share link").inputValue(), page.url()).toString();
  const ctx = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 400, height: 800 }, hasTouch: true, isMobile: true, reducedMotion: "reduce" });
  const shared = await ctx.newPage();
  await shared.goto(link);
  await loaded(shared);
  await shared.getByText("Saved views (1)").click();
  await expect(shared.getByRole("button", { name: /^Delete view/ })).toHaveCount(0);
  await shared.getByRole("button", { name: "Go to Sofa wall" }).click();
  await expect(shared.getByRole("button", { name: "Walk", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(shared.getByLabel("View name")).toHaveCount(0);
  const rooms = shared.getByRole("group", { name: "Room tour" });
  await rooms.getByRole("button", { name: "Start tour" }).click();
  await expect(rooms.getByRole("status")).toContainText(/^Room 1 of [2-9]/);
  await rooms.getByRole("button", { name: "Next room" }).click();
  await expect(rooms.getByRole("status")).toContainText(/^Room 2 of/);
  await expect(rooms.getByRole("button", { name: "Pause tour" })).toHaveCount(0);
  // upright phone: neither panel reaches the stick or Exit
  const box = async (l: Locator) => (await l.boundingBox())!;
  for (const low of [shared.getByRole("group", { name: "Walk stick" }), shared.getByRole("button", { name: "Exit walk" })])
    for (const panel of [rooms, shared.getByRole("group", { name: "Saved views" })])
      expect((await box(panel)).y + (await box(panel)).height).toBeLessThanOrEqual((await box(low)).y);
  await ctx.close();

  await page.goto(`/viewer?project=${id}`);
  await loaded(page);
  await page.getByText("Saved views (1)").click();
  await page.getByRole("button", { name: "Delete view Sofa wall" }).click();
  await expect(page.getByText("Saved views (0)")).toBeVisible();
});
