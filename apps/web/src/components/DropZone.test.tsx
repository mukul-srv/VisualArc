import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import DropZone, { DwgNotice } from "./DropZone";

test("the DWG notice says DXF reads best, with a dismiss control", () => {
  const html = renderToStaticMarkup(<DwgNotice />);
  expect(html).toContain("DXF reads best. We can convert DWG, but the conversion is not always reliable.");
  expect(html).toContain('role="status"');
  expect(html).toMatch(/<button[^>]*>Dismiss<\/button>/);
});

test("the format help is collapsed until opened", () => {
  const html = renderToStaticMarkup(<DropZone accept=".dxf" help={["DXF: Reads best."]} onFile={() => {}} />);
  expect(html).toMatch(/aria-expanded="false"[^>]*aria-label="Supported files"|aria-label="Supported files"[^>]*aria-expanded="false"/);
  expect(html).not.toContain("DXF: Reads best.");
});

test("a zone without help has no ? control", () => {
  expect(renderToStaticMarkup(<DropZone accept=".png" onFile={() => {}} />)).not.toContain("Supported files");
});
