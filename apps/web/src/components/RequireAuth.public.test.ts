import { expect, test } from "vitest";
import { isPublicView } from "./RequireAuth";

test("only share links and bare static models skip sign-in", () => {
  expect(isPublicView("?share=t&project=p")).toBe(true);
  expect(isPublicView("?model=demo_openings")).toBe(true);
  for (const s of ["", "?project=p", "?model=a&project=p", "?model=a&generation=g"]) expect(isPublicView(s)).toBe(false);
});
