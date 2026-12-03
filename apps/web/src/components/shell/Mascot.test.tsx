import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { COMMANDS, type CmdCtx } from "../../lib/commands";
import { MascotPopover, stepActive } from "./Mascot";

const ctx = { commands: COMMANDS, activeKind: "plan", tabs: { tabs: [], active: null }, split: null, narrow: false, sideHref: null, projectId: null } as unknown as CmdCtx;

test("arrows wrap, and start from either end when nothing is active", () => {
  expect(stepActive(-1, 3, true)).toBe(0);
  expect(stepActive(-1, 3, false)).toBe(2);
  expect(stepActive(2, 3, true)).toBe(0);
  expect(stepActive(0, 3, false)).toBe(2);
  expect(stepActive(-1, 0, true)).toBe(-1);
});

test("opens as a combobox with the tab's question first and nothing active", () => {
  const html = renderToStaticMarkup(<MascotPopover ctx={ctx} issues={[]} element={null} onClose={() => {}} />);
  expect(html).toContain('role="combobox"');
  expect(html).not.toContain("aria-activedescendant");
  expect(html).not.toContain('aria-selected="true"');
  expect(html.indexOf("What is wrong with this floor?")).toBeLessThan(html.indexOf("File: New project"));
});
