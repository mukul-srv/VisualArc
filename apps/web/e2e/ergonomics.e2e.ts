import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject, menuItem, openFirstPlan } from "./helpers";

const uid = () => `ergo-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
const SLOW = { timeout: 60_000 }; // the dev server compiles routes slowly under load

/** Click across the plan canvas until `found` is true (no fixture coordinates). */
async function clickUntil(page: Page, found: () => Promise<boolean>) {
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible(SLOW);
  const box = (await canvas.boundingBox())!;
  for (let y = 0.2; y < 0.9; y += 0.1)
    for (let x = 0.2; x < 0.9; x += 0.1) {
      await canvas.click({ position: { x: box.width * x, y: box.height * y } });
      if (await found()) return;
    }
  throw new Error("nothing on the canvas matched");
}

test("tabs: pin, unpin, reorder by mouse, keyboard and menu; order and pin survive a reload", async ({ page }) => {
  test.setTimeout(180_000);
  const tabs = page.getByRole("tablist", { name: "Open tabs" }).getByRole("tab");
  for (const [url, title] of [["/app", "Welcome"], ["/app/profile", "Profile"], ["/app/new", "New project"]]) {
    await page.goto(url);
    await expect(page.getByRole("tab", { name: title })).toBeVisible(SLOW);
  }
  await expect(tabs).toHaveText(["Welcome", "Profile", "New project"]);

  await tabs.nth(2).dragTo(tabs.nth(0));
  await expect(tabs).toHaveText(["New project", "Welcome", "Profile"]);

  await tabs.nth(0).click();
  await page.keyboard.press("Alt+ArrowRight");
  await expect(tabs).toHaveText(["Welcome", "New project", "Profile"]);
  await expect(tabs.nth(1)).toBeFocused();
  await page.keyboard.press("Alt+ArrowRight"); // focus followed the tab, so a second press moves it again
  await expect(tabs).toHaveText(["Welcome", "Profile", "New project"]);
  await page.keyboard.press("Alt+ArrowLeft");
  await expect(tabs).toHaveText(["Welcome", "New project", "Profile"]);
  await expect(page).toHaveURL(/\/app\/new/); // Alt+arrows did not go back or forward in history
  await menuItem(page, "View", "Move tab left");
  await expect(tabs).toHaveText(["New project", "Welcome", "Profile"]);
  await menuItem(page, "View", "Move tab right");
  await expect(tabs).toHaveText(["Welcome", "New project", "Profile"]);

  await menuItem(page, "View", "Pin tab");
  await expect(tabs).toHaveText(["New project", "Welcome", "Profile"]);
  await expect(page.getByRole("button", { name: "Close New project" })).toHaveCount(0);
  await tabs.nth(0).dragTo(tabs.nth(2)); // a pinned tab cannot leave the pinned group
  await expect(tabs).toHaveText(["New project", "Welcome", "Profile"]);
  await expectNoA11yViolations(page);

  await page.reload();
  await expect(tabs).toHaveText(["New project", "Welcome", "Profile"], SLOW);
  await page.getByRole("button", { name: "Unpin New project" }).click();
  await expect(page.getByRole("button", { name: "Close New project" })).toBeVisible();
});

test("breadcrumbs: follow the tab and the selected room, and navigate", async ({ page }) => {
  test.setTimeout(240_000);
  const name = uid();
  await createProject(page, name);
  const tree = await openFirstPlan(page, name);
  const nav = page.getByRole("navigation", { name: "Breadcrumb" });
  const crumbs = nav.getByRole("listitem");
  await expect(crumbs).toHaveText([name, "Level 0"], SLOW);
  await clickUntil(page, async () => (await crumbs.count()) === 3);
  const room = (await crumbs.nth(2).innerText()).trim();
  expect(room).not.toBe("");

  await tree.getByRole("treeitem", { name: "3D model" }).first().click();
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible(SLOW);
  await expect(crumbs).toHaveText([name, "Level 0"], SLOW); // the plan's room does not follow
  const rooms = page.getByRole("complementary", { name: "Inspector" }).getByRole("region", { name: "Rooms" });
  const pick = rooms.getByRole("button").first();
  const picked = (await pick.innerText()).trim();
  await pick.click();
  await expect(crumbs).toHaveText([name, "Level 0", picked]);
  // color-contrast inside the Selection table (MetadataPanel) already fails without this feature: only that is set aside
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  const left = violations.flatMap((v) => v.nodes.filter((n) => !(v.id === "color-contrast" && String(n.target).includes('aria-label="Selection"'))).map((n) => `${v.id}: ${n.target}`));
  expect(left).toEqual([]);

  await nav.getByRole("button", { name: "Level 0" }).click();
  await expect(page).toHaveURL(/\/plan\//, SLOW);
  await expect(crumbs).toHaveText([name, "Level 0", room]); // the plan tab kept its selection
  await nav.getByRole("button", { name }).click();
  await expect(page).toHaveURL(/\/app\/projects\/[^/]+$/, SLOW);
  await expect(nav).toHaveCount(0);
});

test("split: walk keys need focus, a plan save reloads the 3D side keeping unsaved lighting, tabs drag across groups", async ({ page }) => {
  test.setTimeout(300_000);
  const name = uid();
  await createProject(page, name);
  await openFirstPlan(page, name);
  await expect(page.getByLabel("Editable plan")).toBeVisible(SLOW);
  await menuItem(page, "View", "Open to the side");
  const walk = page.getByRole("button", { name: "Walk", exact: true });
  await expect(walk).toBeEnabled(SLOW);
  await expect(page).toHaveURL(/\/model\?floor=/, SLOW);
  const planTitle = page.getByRole("heading", { level: 1, name: /^Edit plan:/ });
  const walking = page.getByRole("heading", { name: /^WASD\/arrows move/ });
  const inspector = page.getByRole("complementary", { name: "Inspector" });

  await walk.click();
  await expect(walking).toBeVisible();
  await planTitle.click();
  await expect(page).toHaveURL(/\/plan\//, SLOW);
  await page.keyboard.press("Escape"); // the 3D side is on screen but not focused
  await expect(walking).toBeVisible();
  await walking.click();
  await expect(page).toHaveURL(/\/model/, SLOW);
  await page.keyboard.press("Escape");
  await expect(walking).toHaveCount(0);

  // unsaved lighting on the 3D side
  await inspector.getByText("Lighting and sun").click();
  await inspector.getByLabel("Latitude").fill("12.5");

  // rename a room on the plan side and save
  await planTitle.click();
  await expect(page).toHaveURL(/\/plan\//, SLOW);
  await page.getByRole("button", { name: "Select / move" }).click();
  const field = inspector.getByLabel("Room name");
  await clickUntil(page, async () => (await field.count()) === 1);
  const renamed = `Study ${Date.now()}`;
  await field.fill(renamed);
  await inspector.getByRole("button", { name: "Rename" }).click();
  await page.getByRole("button", { name: /^Save \(1 change\)/ }).click();
  await expect(page.getByRole("contentinfo").getByRole("status")).toHaveText("Ready", SLOW);

  await page.getByRole("heading", { level: 1, name: /m tall$/ }).click();
  await expect(inspector.getByRole("region", { name: "Rooms" }).getByRole("button", { name: renamed })).toBeVisible(SLOW);
  await inspector.getByText("Lighting and sun").click();
  await expect(inspector.getByLabel("Latitude")).toHaveValue("12.5");

  // drag a tab from the left strip into the right one and back
  const left = page.getByRole("tablist", { name: "Left group tabs" });
  const right = page.getByRole("tablist", { name: "Right group tabs" });
  await left.getByRole("tab", { name: "Welcome" }).dragTo(right.getByRole("tab", { name: /\(3D\)/ }));
  await expect(right.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible();
  await expect(left.getByRole("tab", { name: "Welcome" })).toHaveCount(0);
  await expect(page).toHaveURL(/\/app$/, SLOW);
  await right.getByRole("tab", { name: "Welcome" }).dragTo(left.getByRole("tab", { name: /\(plan\)/ }));
  await expect(left.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible();
});
