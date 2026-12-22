import { expect, test } from "vitest";
import { config } from "./proxy";

const hit = (path: string) => new RegExp(`^${config.matcher}$`).test(path);

test("CSP runs on pages, including dotted paths, and skips static files", () => {
  expect(hit("/")).toBe(true);
  expect(hit("/projects/abc")).toBe(true);
  expect(hit("/share/a.b")).toBe(true);
  expect(hit("/models/house.glb")).toBe(false);
  expect(hit("/landing/hero.webp")).toBe(false);
  expect(hit("/api/projects")).toBe(false);
  expect(hit("/_next/static/x.js")).toBe(false);
});
