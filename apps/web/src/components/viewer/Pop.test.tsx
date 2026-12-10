import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Pop } from "./Pop";

const html = (panelRole?: "group" | "dialog") => renderToStaticMarkup(<Pop label="Info" trigger="i" panelRole={panelRole}>x</Pop>);

test("only a dialog panel announces a popup; a group panel does not", () => {
  expect(html("dialog")).toContain('aria-haspopup="dialog"');
  expect(html()).not.toContain("aria-haspopup");
});
