import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { TraceDialog } from "./TraceDialog";

const file = new File([""], "plan.png", { type: "image/png" });
const noop = () => {};

test("without a project the dialog asks for a name first, and can be cancelled", () => {
  const html = renderToStaticMarkup(<TraceDialog file={file} projectId={null} onCreated={noop} onClose={noop} />);
  expect(html).toMatch(/<dialog[^>]*aria-label="Trace a floor"/);
  expect(html).toContain('aria-label="New project"');
  expect(html).toContain("Next");
  expect(html).toContain("Cancel");
});

test("with a project it goes straight to the trace form", () => {
  const html = renderToStaticMarkup(<TraceDialog file={file} projectId="p1" onCreated={noop} onClose={noop} />);
  expect(html).toContain('aria-label="Trace a floor from an image"');
  expect(html).not.toContain('aria-label="New project"');
});
