import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { clickUntil, createProject, e2eEmail, openFirstPlan, openInspector } from "./helpers";

const SLOW = { timeout: 60_000 };

test("comments: anchors, kept drafts, and the viewer, project and 400px states", async ({ page, browser }) => {
  test.setTimeout(240_000);
  const name = `comments-${Date.now()}`;
  const id = await createProject(page, name);
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await inspector.getByRole("tab", { name: "Comments" }).click(SLOW);
  const panel = inspector.getByRole("tabpanel", { name: "Comments" });
  const box = panel.getByRole("textbox", { name: "New comment" });
  const post = panel.getByRole("button", { name: "Post comment" });
  const list = panel.getByRole("list", { name: "Comment list" });
  await expect(panel).toContainText("No comments yet", SLOW);
  await box.fill("Project note");
  await post.click();
  await expect(list).toContainText("Project note", SLOW);
  await expect(list).toContainText("On the project");
  await expect(box).toHaveValue("");

  // share with a viewer who may not comment yet
  await page.getByRole("tab", { name: "Sharing" }).click();
  const sharing = page.getByRole("region", { name: "Sharing" });
  await sharing.getByLabel("Email").fill(e2eEmail("viewer"));
  await sharing.getByLabel("New viewer can comment").uncheck();
  await sharing.getByRole("button", { name: "Add" }).click();
  const may = sharing.getByRole("checkbox", { name: `${e2eEmail("viewer")} can comment` });
  await expect(may).not.toBeChecked(SLOW);

  const context = await browser.newContext({ storageState: "e2e/.auth/viewer.json" });
  const viewer = await context.newPage();
  await viewer.goto(`/app/projects/${id}`);
  await openInspector(viewer);
  const theirs = viewer.getByRole("complementary", { name: "Inspector" });
  await theirs.getByRole("tab", { name: "Comments" }).click(SLOW);
  await expect(theirs).toContainText("turned commenting off for your access", SLOW);
  await expect(theirs).toContainText("Project note");
  await expect(theirs.getByRole("textbox", { name: "New comment" })).toHaveCount(0);

  await may.click(); // the box follows the server, so not check()
  await expect(may).toBeChecked(SLOW);
  await theirs.getByRole("button", { name: "Refresh comments" }).click();
  await theirs.getByRole("textbox", { name: "New comment" }).fill("Viewer draft");
  // the owner switches comments off while the viewer is typing: refused, nothing lost
  const all = sharing.getByRole("checkbox", { name: "Allow comments on this project" });
  await all.click();
  await expect(all).not.toBeChecked(SLOW);
  await theirs.getByRole("button", { name: "Post comment" }).click();
  await expect(theirs).toContainText("turned comments off for this project", SLOW);
  await expect(theirs.getByRole("textbox", { name: "New comment" })).toHaveValue("Viewer draft");
  await expect(theirs.getByRole("button", { name: "Post comment" })).toBeDisabled();
  await expect(panel).toContainText("You can turn them on under Sharing", SLOW);
  await all.click();
  await expect(all).toBeChecked(SLOW);
  await context.close();

  // element anchor in the plan; a draft stays with its own target
  await openFirstPlan(page, name);
  const on = panel.getByLabel("Comment on");
  await expect(on.getByRole("option", { name: /^Floor: / })).toBeAttached(SLOW);
  await box.fill("Floor draft");
  await clickUntil(page, async () => (await on.getByRole("option").count()) === 3);
  // text already typed holds its target: a new selection does not move it
  await expect(on).toHaveValue("floor");
  await expect(box).toHaveValue("Floor draft");
  await on.selectOption("element");
  await expect(box).toHaveValue("");
  await expect(panel).toContainText("Unsent text is also kept for: Floor: ");
  await box.fill("Element note");
  await inspector.getByRole("tab", { name: "Properties" }).click();
  await inspector.getByRole("tab", { name: "Comments" }).click();
  await expect(box).toHaveValue("Element note", SLOW);
  await post.click();
  await expect(list).toContainText("Element note", SLOW);
  await expect(list).toContainText("On element ");
  // a chosen kind that disappears blocks posting instead of falling back
  await page.getByRole("tab", { name: new RegExp(`^${name}$`) }).click();
  await openInspector(page); // a project tab starts with its inspector collapsed
  await expect(panel).toContainText("is not selected in this view, so nothing can be posted", SLOW);
  await expect(box).toHaveCount(0);
  await expect(post).toBeDisabled();
  await on.selectOption("project");
  await expect(box).toHaveValue("");
  await page.getByRole("tab", { name: /\(plan\)/ }).click();
  await on.selectOption("floor");
  await expect(box).toHaveValue("Floor draft");
  await expectNoA11yViolations(page);

  await page.setViewportSize({ width: 400, height: 800 });
  await expect(inspector).toBeHidden();
  await page.getByRole("button", { name: "Inspector" }).click();
  await expect(box).toHaveValue("Floor draft", SLOW);
  expect(await inspector.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  await expectNoA11yViolations(page);
});
