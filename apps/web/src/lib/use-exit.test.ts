import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useExit as exit } from "./use-exit"; // aliased: the stand-in below is not a component

// no DOM renderer is installed: drive the hook with a one-state, one-effect stand-in for React
const react = vi.hoisted(() => ({ state: undefined as unknown, dirty: false, effect: undefined as undefined | (() => void | (() => void)) }));
vi.mock("react", () => ({
  useState: (initial: unknown) => {
    react.state ??= initial;
    return [react.state, (v: unknown) => { react.dirty ||= v !== react.state; react.state = v; }];
  },
  useEffect: (fn: () => void) => { react.effect = fn; },
}));

let cleanup: void | (() => void);
const render = (open: boolean) => {
  let out;
  do { react.dirty = false; out = exit(open, 200); } while (react.dirty);
  cleanup?.();
  cleanup = react.effect?.();
  return out;
};

beforeEach(() => { vi.useFakeTimers(); react.state = undefined; cleanup = undefined; });
afterEach(() => vi.useRealTimers());

test("a closed element stays mounted and closing until the exit time has passed", () => {
  expect(render(false)).toEqual({ mounted: false, closing: false });
  expect(render(true)).toEqual({ mounted: true, closing: false });
  expect(render(false)).toEqual({ mounted: true, closing: true });
  vi.advanceTimersByTime(199);
  expect(react.state).toBe(true);
  vi.advanceTimersByTime(1);
  expect(render(false)).toEqual({ mounted: false, closing: false });
});

test("reopening while closing cancels the unmount", () => {
  render(true);
  render(false);
  render(true);
  vi.advanceTimersByTime(500);
  expect(render(true)).toEqual({ mounted: true, closing: false });
});
