import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import type { PdfPage } from "../lib/pdf-scale";
import { PdfScalePanel } from "./PdfScalePanel";

const page = (over: Partial<PdfPage> = {}): PdfPage => ({ number: 1, width_pt: 600, height_pt: 800, vector_objects: 50, images: 0, raster_only: false, groups: [], scale_candidates: [], ...over });
const render = (pages: PdfPage[]) => renderToStaticMarkup(<PdfScalePanel pages={pages} busy={false} onConvert={() => {}} />);

test("a usable page can be converted", () => {
  const html = render([page()]);
  expect(html).not.toContain('role="alert"');
  expect(html).not.toMatch(/disabled=""[^>]*>Convert page 1/);
});

test("a picture-only page says so and cannot be converted", () => {
  const html = render([page({ raster_only: true, images: 1 })]);
  expect(html).toContain("No page of this PDF can be converted");
  expect(html).toMatch(/disabled=""[^>]*>Convert page 1/);
});

test("only the printed-ratio scale is offered", () => {
  const html = render([page()]);
  expect(html).not.toMatch(/Two points|PDF points|aria-label="x1"/);
  expect(html).toContain("I confirm this scale is correct");
});
