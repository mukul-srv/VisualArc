import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { clickUntil, createProject, menuItem, openFirstPlan, openInspector } from "./helpers";

const SLOW = { timeout: 60_000 };

test("provenance tab: follows the focused group's selection with an empty state; project tabs keep the inspector", async ({ page }) => {
  test.setTimeout(240_000);
  const name = `prov-${Date.now()}`;
  const pid = await createProject(page, name);
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  // a project tab has no properties, but its inspector tabs stay reachable; Welcome has nothing to inspect
  await expect(inspector.getByRole("tab", { name: "Versions" })).toBeVisible(SLOW);
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  await expect(inspector.getByRole("tabpanel", { name: "Provenance" })).toContainText("No element can be selected");
  await expectNoA11yViolations(page);
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(SLOW);
  await expect(inspector).toBeHidden();
  await page.goto(`/app/projects/${pid}`);

  await openFirstPlan(page, name);
  await openInspector(page); // a reload starts collapsed and on Properties
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  const panel = inspector.getByRole("tabpanel", { name: "Provenance" });
  await expect(panel).toContainText("Select an element", SLOW);
  await page.getByRole("button", { name: "Select / move" }).click();
  const shown = panel.getByRole("region", { name: "Provenance of the selection" });
  await clickUntil(page, async () => (await shown.count()) === 1);
  await expect(shown).toContainText("not part of your drawing");
  await expect(shown.getByRole("heading", { name: "Issues on these source entities" })).toBeVisible();
  await expect(shown).not.toContainText("Loading issues");
  const planTitle = await shown.getByRole("heading", { level: 2 }).innerText();
  await expectNoA11yViolations(page);

  // the mascot answers from the same selection and the same issue list
  const mascot = page.getByRole("button", { name: "Mascot assistant" });
  const popover = page.getByRole("dialog", { name: "Mascot assistant" });
  const answer = popover.getByRole("region", { name: "Answer" });
  await mascot.click();
  await page.keyboard.press("ArrowDown"); // first row: what is wrong with this floor
  await page.keyboard.press("Enter");
  await expect(answer).toContainText("The Issues panel lists no issues for this tab.");
  await popover.getByRole("option", { name: /selected element/ }).click();
  await expect(answer).toContainText(`${planTitle} `);
  await expect(popover.getByRole("combobox")).toBeFocused();
  await expectNoA11yViolations(page);
  await page.keyboard.press("Escape");
  await expect(mascot).toBeFocused();

  // the 3D side has its own selection, and the plan's does not follow
  await menuItem(page, "View", "Open to the side");
  await expect(page).toHaveURL(/\/model\?floor=/, SLOW);
  await expect(panel).toContainText("Select an element", SLOW);
  await inspector.getByRole("tab", { name: "Properties" }).click();
  await inspector.getByRole("region", { name: "Rooms" }).getByRole("button").first().click(SLOW);
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  await expect(shown.getByRole("heading", { level: 2 })).toContainText("Room");
  await expect(shown).toContainText("Area (inner wall faces)");
  await expect(shown).not.toContainText("Loading issues");
  await expectNoA11yViolations(page);

  await page.getByRole("heading", { level: 1, name: /^Edit plan:/ }).click();
  await expect(shown.getByRole("heading", { level: 2 })).toHaveText(planTitle);
});
