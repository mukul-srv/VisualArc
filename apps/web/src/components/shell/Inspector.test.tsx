import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Inspector, inspectorTabOf } from "./Inspector";

test("a stored tab is restored; anything else falls back to Properties", () => {
  expect(inspectorTabOf("Comments")).toBe("Comments");
  for (const v of [undefined, null, "comments", 3]) expect(inspectorTabOf(v)).toBe("Properties");
});

test("one tab is selected and tabbable; the other panels stay in the page but hidden", () => {
  const html = renderToStaticMarkup(<Inspector tab="Versions" onTab={() => {}} rootRef={null} provenanceRef={null} />);
  expect(html.match(/role="tab"/g)).toHaveLength(4);
  expect(html.match(/role="tabpanel"/g)).toHaveLength(4);
  expect(html.match(/aria-selected="true"/g)).toHaveLength(1);
  expect(html).toMatch(/id="inspector-tab-Versions" aria-selected="true"[^>]*tabindex="0"/);
  expect(html.match(/hidden=""/g)).toHaveLength(3);
  expect(html).not.toMatch(/id="inspector-panel-Versions"[^>]*hidden/);
});
