import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import LandingAuth, { blocksScrollKey, otherMode } from "./LandingAuth";

// jsdom is not installed: the dialog, focus and scroll-lock effects need a browser, so the
// e2e suite covers them. Here: the server markup and the pure helpers those effects call.

test("pop-up renders nothing before the first click (no server markup)", () => {
  expect(renderToStaticMarkup(<LandingAuth />)).toBe("");
});

test("arrow keys and the switch link move between log in and sign up", () => {
  expect(otherMode("login")).toBe("register");
  expect(otherMode("register")).toBe("login");
});

test("page keys always stop the page behind from scrolling", () => {
  expect(blocksScrollKey("PageUp", false)).toBe(true);
  expect(blocksScrollKey("PageDown", true)).toBe(true);
});

test("arrows, space, Home and End are only blocked outside a control", () => {
  for (const key of ["ArrowUp", "ArrowDown", " ", "Home", "End"]) {
    expect(blocksScrollKey(key, false)).toBe(true);
    expect(blocksScrollKey(key, true)).toBe(false);
  }
});

test("other keys are never blocked", () => {
  expect(blocksScrollKey("Tab", false)).toBe(false);
  expect(blocksScrollKey("Enter", false)).toBe(false);
});
