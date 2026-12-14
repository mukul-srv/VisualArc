import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { viewerReady } from "./helpers";

// Multi-storey IFC: a 2-floor project (fixture_f2 split into two floors) is exported as IFC, imported back, and its storeys
// are listed with elevations. The import creates the project; then its 3D viewer opens and the floor switch changes floor.
const input = (f: string) => path.resolve(__dirname, "../../../fixtures/input", f);
const SLOW = { timeout: 90_000 };
const projectId = (page: Page) => page.url().split("/projects/")[1].split(/[/?#]/)[0];
const review = (page: Page) => page.getByRole("region", { name: "Review", exact: true });

test("multi-storey IFC: storeys listed with elevations, imported, 3D viewer opens, floor switch works", async ({ page }) => {
  test.setTimeout(480_000);

  // 1. a 2-floor project from the drawing, built as the source of the IFC
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(input("fixture_f2.dxf"));
  await expect(page.getByRole("heading", { name: "Floors found in this drawing" })).toBeVisible(SLOW);
  await page.getByLabel("Project name").fill(`ifc-src-${Date.now()}`);
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Review before saving" })).toBeVisible(SLOW);
  await expect(review(page).getByRole("status", { name: "Detected" })).toHaveText(/2 floors/);
  await page.getByRole("button", { name: "Create 3D model" }).click();
  await expect(page).toHaveURL(/\/projects\//, SLOW);
  const srcPid = projectId(page);

  // 2. export that project as IFC (the file the user would receive)
  const res = await page.request.get(`/api/v1/projects/${srcPid}/export/ifc`);
  expect(res.ok()).toBeTruthy();
  const ifc = await res.body();
  expect(ifc.toString("utf8", 0, 12)).toBe("ISO-10303-21");

  // 3. upload it: every storey is listed with its elevation before import
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles({ name: "qa-storeys.ifc", mimeType: "application/octet-stream", buffer: ifc });
  await expect(page.getByText(/^Storeys \(each becomes a floor/)).toBeVisible(SLOW);
  const storeys = page.getByText(/^Storeys \(each becomes a floor/).locator("xpath=following-sibling::ul[1]/li");
  await expect(storeys).toHaveCount(2);
  for (const li of await storeys.all()) await expect(li).toContainText(/elevation -?\d+ mm/);

  // 4. import (this builds the project), then open the project
  const name = `ifc-in-${Date.now()}`;
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Import IFC" }).click();
  await expect(page).toHaveURL(/\/projects\//, SLOW);
  await page.goto(`/app/projects/${projectId(page)}`);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible(SLOW);
  const floors = page.getByRole("list", { name: "Floors" }).getByRole("listitem");
  await expect(floors).toHaveCount(2);

  // 5. 3D viewer opens on the project (two floors: project-level "Open in viewer", not a per-floor "View in 3D")
  const openViewer = page.getByRole("toolbar", { name: "Project actions" });
  await openViewer.getByRole("button", { name: "Open in viewer", exact: true }).or(openViewer.getByRole("link", { name: "Open in viewer", exact: true })).click();
  await expect(viewerReady(page)).toBeVisible(SLOW);
  const bar = page.getByRole("toolbar", { name: "Viewer tools" });
  const view = bar.getByRole("group", { name: "View", exact: true });
  if (!(await view.isVisible())) await bar.getByRole("button", { name: "View", exact: true }).click();
  const list = view.getByRole("group", { name: "Floors" });
  const buttons = list.getByRole("button");
  await expect(buttons).toHaveCount(2);

  // 6. floor switch: the picked floor changes, and only one floor is pressed
  const [a, b] = [await buttons.nth(0).innerText(), await buttons.nth(1).innerText()];
  await expect(buttons.nth(0)).toHaveAttribute("aria-pressed", "true");
  await buttons.nth(1).click();
  await expect(buttons.nth(1)).toHaveAttribute("aria-pressed", "true");
  await expect(buttons.nth(0)).toHaveAttribute("aria-pressed", "false");
  expect(a).not.toBe(b);
  await buttons.nth(0).click();
  await expect(buttons.nth(0)).toHaveAttribute("aria-pressed", "true");
  await expect(viewerReady(page)).toBeVisible();
});
