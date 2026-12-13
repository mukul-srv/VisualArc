import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { createProject } from "./helpers";

const input = (f: string) => path.resolve(__dirname, "../../../fixtures/input", f);
const SLOW = { timeout: 90_000 };
const projectId = (page: Page) => page.url().split("/projects/")[1].split(/[/?#]/)[0];

async function pick(page: Page, file: string | { name: string; mimeType: string; buffer: Buffer }) {
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(typeof file === "string" ? input(file) : file);
}
const review = (page: Page) => page.getByRole("region", { name: "Review", exact: true });
async function check(page: Page) {
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Review before saving" })).toBeVisible(SLOW);
}
async function build(page: Page) {
  await page.getByRole("button", { name: "Create 3D model" }).click();
  await expect(page).toHaveURL(/\/app\/(models|projects)\//, SLOW);
}

test("PDF: scale must be confirmed, then it builds a 3D model", async ({ page }) => {
  test.setTimeout(240_000);
  await pick(page, "fixture_plan.pdf");
  await expect(page.getByRole("heading", { name: "PDF scale" })).toBeVisible(SLOW);
  const convert = page.getByRole("button", { name: /^Convert page/ });
  await convert.click();
  await expect(page.getByRole("alert").filter({ hasText: /confirm|scale/i }).first()).toBeVisible(); // never converted unconfirmed
  await expect(page.getByRole("heading", { name: "What we found" })).toHaveCount(0);

  const use = page.getByRole("button", { name: "Use this" }).first();
  if (await use.isVisible()) await use.click();
  else await page.getByLabel("Scale ratio N of 1:N").fill("100");
  await page.getByLabel("I confirm this scale is correct").check();
  await convert.click();
  await expect(page.getByRole("heading", { name: "What we found" })).toBeVisible(SLOW);
  await expect(page.getByRole("button", { name: "Change page or scale" })).toBeVisible();
  await check(page);
  await expect(review(page).getByRole("status", { name: "Detected" })).toHaveText(/1 floor · scale .+ · [1-9]\d* walls/);
  await build(page);
  await expect(page.getByRole("button", { name: "Model info" })).toBeVisible({ timeout: 60_000 });
});

test("layer conventions: a changed role changes the rebuilt result and is saved on the project", async ({ page }) => {
  test.setTimeout(300_000);
  await pick(page, "fixture_nonstandard.dxf"); // layers WALLS, DOORS, WINDOWS, ROOMS: none known to the default preset
  await expect(page.getByRole("heading", { name: "What we found" })).toBeVisible(SLOW);
  await page.getByText("More options", { exact: true }).click();
  const role = (layer: string) => page.getByLabel(`Role for layer ${layer}`);
  await expect(role("WALLS")).toBeVisible();
  const stats = review(page).locator("p").filter({ hasText: /^\d+ walls,/ });

  // walls alone: the door and window gaps are ambiguous jamb pairs, so the build is blocked
  await role("WALLS").selectOption({ label: "wall" });
  await expect(page.getByText(/Blocking issues \(\d+\)/)).toBeVisible(SLOW);
  await expect(page.getByRole("button", { name: "Check my plan", exact: true })).toBeDisabled();

  // mapping the opening layers clears it and the rebuilt result has the openings
  await role("DOORS").selectOption({ label: "door" });
  await role("WINDOWS").selectOption({ label: "window" });
  await expect(page.getByRole("button", { name: "Check my plan", exact: true })).toBeEnabled(SLOW);
  await expect(page.getByText(/Blocking issues \(\d+\)/)).toHaveCount(0);
  await check(page);
  await expect(stats).toContainText(/[1-9]\d* doors and windows/);

  // saved on the project: build it into a new project, then read the mapping back on the project page
  await review(page).getByRole("button", { name: "Back to settings" }).click();
  await page.getByLabel("Add to a project (multi-floor)").check();
  await page.getByLabel(/^Project id \(existing\) or name/).fill(`conv-${Date.now()}`);
  const floorName = page.getByRole("textbox", { name: "Floor name" });
  if (!(await floorName.inputValue())) await floorName.fill("Ground");
  await check(page);
  await build(page);
  await expect(page).toHaveURL(/\/projects\//, SLOW);
  const pid = projectId(page);
  await page.goto(`/app/projects/${pid}`);
  await page.getByText("Layer conventions (advanced)").click();
  await expect(role("WALLS")).toHaveValue("wall");
  await expect(role("DOORS")).toHaveValue("door");
  await expect(role("WINDOWS")).toHaveValue("window");
  await page.reload();
  await page.getByText("Layer conventions (advanced)").click();
  await expect(role("WALLS")).toHaveValue("wall");
});

test("multi-floor sheet: the floors are listed and each is built as a floor of one project", async ({ page }) => {
  test.setTimeout(240_000);
  await pick(page, "fixture_f2.dxf");
  await expect(page.getByRole("heading", { name: "Floors found in this drawing" })).toBeVisible(SLOW);
  const name = `split-${Date.now()}`;
  await page.getByLabel("Project name").fill(name);
  await check(page);
  await expect(review(page).getByRole("status", { name: "Detected" })).toHaveText(/2 floors/);
  await build(page);
  await expect(page).toHaveURL(/\/projects\//, SLOW);
  const pid = projectId(page);
  await page.goto(`/app/projects/${pid}`);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible(SLOW);
  await expect(page.getByRole("list", { name: "Floors" }).getByRole("listitem")).toHaveCount(2);
});

test("IFC: a project's IFC export imports back as a project with its storeys", async ({ page }) => {
  test.setTimeout(300_000);
  const pid = await createProject(page, `ifc-src-${Date.now()}`);
  const res = await page.request.get(`/api/v1/projects/${pid}/export/ifc`);
  expect(res.ok()).toBeTruthy();
  await pick(page, { name: "qa-roundtrip.ifc", mimeType: "application/octet-stream", buffer: await res.body() });
  await expect(page.getByText("Storeys (each becomes a floor", { exact: false })).toBeVisible(SLOW);
  const name = `ifc-in-${Date.now()}`;
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Import IFC" }).click();
  await expect(page).toHaveURL(/\/projects\//, SLOW);
  await page.goto(`/app/projects/${projectId(page)}`);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible(SLOW);
  await expect(page.getByRole("list", { name: "Floors" }).getByRole("listitem")).toHaveCount(1);
});
