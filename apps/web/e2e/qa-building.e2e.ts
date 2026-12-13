import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { createProject } from "./helpers";

const SLOW = { timeout: 90_000 };
const input = (f: string) => path.resolve(__dirname, "../../../fixtures/input", f);
const floors = (page: Page) => page.getByRole("list", { name: "Floors" }).getByRole("listitem");

/** Add a floor through the project's own "Add floor" action, then come back to the project page. */
async function addFloor(page: Page, pid: string, name: string, elevation: string, file = "fixture_a.dxf") {
  await page.goto(`/app/projects/${pid}`);
  await page.getByRole("toolbar", { name: "Project actions" }).getByRole("link", { name: "Add floor" }).click();
  await expect(page.getByRole("heading", { name: /^Add a floor to / })).toBeVisible(SLOW);
  await page.getByLabel("Floor plan file").setInputFiles(input(file));
  await expect(page.getByRole("heading", { name: "What we found" })).toBeVisible(SLOW);
  await page.getByRole("textbox", { name: "Floor name" }).fill(name);
  await page.getByLabel("Floor elevation (mm)").fill(elevation);
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Review before saving" })).toBeVisible(SLOW);
  await page.getByRole("button", { name: "Create 3D model" }).click();
  await expect(page.getByRole("button", { name: "Model info" })).toBeVisible(SLOW);
  await page.goto(`/app/projects/${pid}`);
}

test("floors: add a second floor, rename it, change its height offset, remove it", async ({ page }) => {
  test.setTimeout(360_000);
  const pid = await createProject(page, `bld-${Date.now()}`);
  await page.goto(`/app/projects/${pid}`);
  await expect(floors(page)).toHaveCount(1, SLOW);

  await addFloor(page, pid, "Upper deck", "3200");
  await expect(floors(page)).toHaveCount(2, SLOW);
  await expect(floors(page).filter({ hasText: "Upper deck at 3200 mm" })).toHaveCount(1);

  // rename
  const upper = floors(page).nth(1); // by position: while renaming, the name sits in an input, not in text
  await upper.getByText("More", { exact: true }).click();
  await upper.getByRole("button", { name: "Rename" }).click();
  await upper.getByRole("textbox", { name: /^New name for/ }).fill("Attic");
  await upper.getByRole("button", { name: "Save" }).click();
  await expect(floors(page).filter({ hasText: "Attic at 3200 mm" })).toHaveCount(1, SLOW);
  await page.reload();
  await expect(floors(page).filter({ hasText: "Attic at 3200 mm" })).toHaveCount(1, SLOW);

  // height offset: the plan shifts, the stated elevation stays
  await page.getByText("Building: floor offsets and stair pairs").click();
  await page.getByLabel("Attic offset X").fill("1500");
  await page.getByRole("listitem").filter({ has: page.getByLabel("Attic offset X") }).getByRole("button", { name: "Set offset" }).click();
  await expect(page.getByText("Attic (set by you)")).toBeVisible(SLOW);
  await page.reload();
  await page.getByText("Building: floor offsets and stair pairs").click();
  await expect(page.getByLabel("Attic offset X")).toHaveValue("1500");
  await expect(floors(page).filter({ hasText: "Attic at 3200 mm" })).toHaveCount(1);

  // remove
  const attic = floors(page).filter({ hasText: "Attic" });
  await attic.getByText("More", { exact: true }).click();
  await attic.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("button", { name: "Confirm remove" }).click();
  await expect(floors(page)).toHaveCount(1, SLOW);
  await expect(page.getByText("Attic at 3200 mm")).toHaveCount(0);
  await expect(page.getByText("Building: floor offsets and stair pairs")).toHaveCount(0); // one floor: no building panel
});

test("stairs: a stair on two floors is paired, and the pair can be unpaired and paired again", async ({ page }) => {
  test.setTimeout(360_000);
  const pid = await createProject(page, `stairs-${Date.now()}`, "fixture_stairs.dxf");
  await addFloor(page, pid, "Level 2", "3200", "fixture_stairs.dxf");
  await expect(floors(page)).toHaveCount(2, SLOW);
  await page.getByText("Building: floor offsets and stair pairs").click();
  const pairs = page.getByRole("listitem").filter({ has: page.getByRole("button", { name: /^(Accept|Unpair|Pair again)$/ }) });
  await expect(page.getByText("No stairs are paired.")).toHaveCount(0, SLOW);
  const first = pairs.first();
  await expect(first).toContainText(/: (auto|confirmed) \(\d+% overlap\)/);

  if (/: auto/.test(await first.innerText())) {
    await first.getByRole("button", { name: "Accept" }).click();
    await expect(first).toContainText(": confirmed", SLOW);
  }
  await first.getByRole("button", { name: "Unpair" }).click();
  await expect(first).toContainText(": rejected", SLOW);
  await expect(first).not.toContainText("% overlap");
  await expect(page.getByText(/is unpaired\. Pair with/).first()).toBeVisible(); // offered to pair by hand
  await page.reload();
  await page.getByText("Building: floor offsets and stair pairs").click();
  await expect(pairs.first()).toContainText(": rejected", SLOW);

  await pairs.first().getByRole("button", { name: "Pair again" }).click();
  await expect(pairs.first()).toContainText(": confirmed", SLOW);
});
