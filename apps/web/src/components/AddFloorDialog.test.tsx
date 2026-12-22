import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { vi } from "vitest";
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => {}, replace: () => {}, refresh: () => {} }) }));
import { AddFloorDialog } from "./AddFloorDialog";

test("the add-floor dialog is a named native dialog with a way out", () => {
  const html = renderToStaticMarkup(<AddFloorDialog projectId="p1" onAdded={() => {}} onClose={() => {}} />);
  expect(html).toMatch(/<dialog[^>]*aria-label="Add floor"/);
  expect(html).toContain("Close");
});
