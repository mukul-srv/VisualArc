import { afterEach, expect, it, vi } from "vitest";
import { revealRadius, THEME_MS, transitionTheme } from "./theme-transition";

const setup = (o: { reduced?: boolean; vt?: boolean }) => {
  const attrs = new Set<string>();
  const animate = vi.fn();
  const startViewTransition = vi.fn((cb: () => void) => {
    cb();
    return { ready: Promise.resolve(), finished: Promise.resolve() };
  });
  vi.stubGlobal("matchMedia", () => ({ matches: !!o.reduced }));
  vi.stubGlobal("innerWidth", 400);
  vi.stubGlobal("innerHeight", 300);
  vi.stubGlobal("document", {
    documentElement: { setAttribute: (k: string) => attrs.add(k), removeAttribute: (k: string) => attrs.delete(k), animate },
    ...(o.vt ? { startViewTransition } : {}),
  });
  return { attrs, animate, startViewTransition };
};
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("the reveal circle reaches the farthest corner", () => {
  expect(revealRadius({ x: 0, y: 0 }, 400, 300)).toBe(500);
  expect(revealRadius({ x: 400, y: 300 }, 400, 300)).toBe(500);
  expect(revealRadius({ x: 200, y: 150 }, 400, 300)).toBe(250);
});

it("reduced motion: the change is instant, nothing animates", () => {
  const s = setup({ reduced: true, vt: true });
  const change = vi.fn();
  transitionTheme(change);
  expect(change).toHaveBeenCalledOnce();
  expect(s.startViewTransition).not.toHaveBeenCalled();
  expect(s.attrs.size).toBe(0);
});

it("with the View Transitions API: the change runs inside it and the new look is revealed from the toggle", async () => {
  const s = setup({ vt: true });
  const change = vi.fn();
  transitionTheme(change, { x: 100, y: 50 });
  expect(s.startViewTransition).toHaveBeenCalledWith(change);
  await Promise.resolve();
  await Promise.resolve();
  expect(s.animate).toHaveBeenCalledOnce();
  const [frames, opts] = s.animate.mock.calls[0];
  expect(frames.clipPath[0]).toBe("circle(0px at 100px 50px)");
  expect(opts).toMatchObject({ duration: THEME_MS, pseudoElement: "::view-transition-new(root)" });
});

it("without the API: the page cross-fades through data-theming, removed after the duration", () => {
  vi.useFakeTimers();
  const s = setup({});
  const change = vi.fn();
  transitionTheme(change);
  expect(change).toHaveBeenCalledOnce();
  expect(s.attrs.has("data-theming")).toBe(true);
  vi.advanceTimersByTime(THEME_MS + 60);
  expect(s.attrs.has("data-theming")).toBe(false);
});

it("a rapid second toggle keeps data-theming until its own end", () => {
  vi.useFakeTimers();
  const s = setup({});
  transitionTheme(vi.fn());
  vi.advanceTimersByTime(THEME_MS - 100);
  transitionTheme(vi.fn());
  vi.advanceTimersByTime(200); // the first one's timer has fired
  expect(s.attrs.has("data-theming")).toBe(true);
  vi.advanceTimersByTime(THEME_MS);
  expect(s.attrs.has("data-theming")).toBe(false);
});

it("a throwing startViewTransition falls back to the cross-fade", () => {
  const s = setup({ vt: true });
  s.startViewTransition.mockImplementationOnce(() => { throw new Error("nope"); });
  const change = vi.fn();
  transitionTheme(change);
  expect(change).toHaveBeenCalledOnce();
  expect(s.attrs.has("data-theming")).toBe(true);
});
