import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { landingHtml } from "./landing-html";

const body = readFileSync(new URL("../landing/body.html", import.meta.url), "utf8");

test("the header account control is there with an API and gone on the demo-only host", () => {
  const full = landingHtml(body, false);
  expect(full).toContain('href="/login" data-auth="pending">Log in / Create account</a>');
  expect(full).toContain("Create account");
  const demo = landingHtml(body, true);
  expect(demo).not.toContain("head-auth");
  expect(demo).not.toContain('href="/login"');
});
