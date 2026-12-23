import { expect, test } from "vitest";
import { trimTrailingSlashes } from "./slashes";

test("drops only trailing slashes", () => {
  expect(trimTrailingSlashes("https://x.test///")).toBe("https://x.test");
  expect(trimTrailingSlashes("/a/b")).toBe("/a/b");
  expect(trimTrailingSlashes("///")).toBe("");
  expect(trimTrailingSlashes("")).toBe("");
});
