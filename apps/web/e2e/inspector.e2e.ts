import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, menuItem, openFirstPlan } from "./helpers";

const SLOW = { timeout: 60_000 };

test("inspector tabs: keyboard, panels keep their state, follow the focused group, last tab survives a reload", async ({ page }) => {
  test.setTimeout(240_000);
  const name = `inspector-${Date.now()}`;
  await createProject(page, name);
  await openFirstPlan(page, name);
  await expect(page.getByLabel("Editable plan")).toBeVisible(SLOW);
  await menuItem(page, "View", "Open to the side");
  await expect(page).toHaveURL(/\/model\?floor=/, SLOW);

  const inspector = page.getByRole("complementary", { name: "Inspector" });
  const tabs = inspector.getByRole("tablist", { name: "Inspector sections" }).getByRole("tab");
  await expect(tabs).toHaveText(["Properties", "Provenance", "Versions", "Comments"], SLOW);
  const tab = (n: string) => inspector.getByRole("tab", { name: n });
  const rooms = inspector.getByRole("region", { name: "Rooms" });
  await rooms.getByRole("button").first().click(SLOW);
  await inspector.getByText("Lighting and sun").click();
  await inspector.getByLabel("Latitude").fill("12.5");
  await expectNoA11yViolations(page); // includes the Selection table

  await tab("Properties").focus();
  for (const [key, to] of [["ArrowRight", "Provenance"], ["End", "Comments"], ["ArrowRight", "Properties"], ["ArrowLeft", "Comments"], ["Home", "Properties"], ["End", "Comments"]]) {
    await page.keyboard.press(key);
    await expect(tab(to)).toBeFocused();
    await expect(inspector.getByRole("tab", { name: to, selected: true })).toBeVisible();
  }
  await expect(inspector.getByRole("tabpanel", { name: "Comments" })).toContainText("not available yet");
  await expect(rooms).toBeHidden();
  await expectNoA11yViolations(page);

  await tab("Properties").click();
  await expect(inspector.getByLabel("Latitude")).toHaveValue("12.5");
  await expect(inspector.getByRole("complementary", { name: "Selection" }).getByRole("table")).toBeVisible();

  // the other group: its panels replace these under Properties
  await page.getByRole("heading", { level: 1, name: /^Edit plan:/ }).click();
  await expect(page).toHaveURL(/\/plan\//, SLOW);
  await expect(inspector.getByRole("tabpanel", { name: "Properties" })).toContainText("Select a wall, opening or room");
  await expect(rooms).toHaveCount(0);

  await tab("Versions").click();
  await page.reload();
  await expect(inspector.getByRole("tab", { name: "Versions", selected: true })).toBeVisible(SLOW);
});
