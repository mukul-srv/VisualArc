import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject } from "./helpers";

const SLOW = { timeout: 60_000 };

test("versions tab: compares two versions of the focused tab's project", async ({ page }) => {
  test.setTimeout(240_000);
  await createProject(page, `vers-${Date.now()}`);
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await inspector.getByRole("tab", { name: "Versions" }).click(SLOW);
  const panel = inspector.getByRole("tabpanel", { name: "Versions" });
  await expect(panel).toContainText("nothing to compare yet", SLOW);

  const floor = page.getByRole("list", { name: "Floors" }).getByRole("listitem").first();
  await floor.getByText("More", { exact: true }).click();
  await floor.getByRole("button", { name: "Rename" }).click();
  await floor.getByRole("textbox", { name: /^New name for/ }).fill("Renamed floor");
  await floor.getByRole("button", { name: "Save" }).click();

  const shown = panel.getByRole("region", { name: "Version comparison" });
  await expect(shown.getByRole("list", { name: "Floors and edits" })).toContainText("After: Renamed floor", SLOW);
  await expect(shown).toContainText("Geometry inside a generation is not compared");
  await expect(shown.getByLabel("From version")).toHaveValue("1");
  await expect(shown.getByLabel("To version")).toHaveValue("2");
  await expectNoA11yViolations(page);

  await shown.getByLabel("From version").selectOption("2");
  await expect(shown).toContainText("No recorded differences", SLOW);

  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(SLOW);
  await expect(inspector).toBeHidden();
});
