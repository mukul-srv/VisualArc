import { expect, test, vi } from "vitest";
import { gated, runTrace } from "./pathtrace";

test("a gated tracer samples only while ready", () => {
  let n = 0;
  let ready = false;
  const submitted = vi.fn();
  const t = gated({ get samples() { return n; }, renderSample: () => void n++ }, () => ready, submitted);
  t.renderSample();
  expect([t.samples, submitted.mock.calls.length]).toEqual([0, 0]);
  ready = true;
  t.renderSample();
  expect([t.samples, submitted.mock.calls.length]).toEqual([1, 1]);
});

test("time spent paused does not count towards the time limit", async () => {
  let n = 0;
  let paused = false;
  let now = 0;
  let frame = () => {};
  const t = gated({ get samples() { return n; }, renderSample: () => void n++ }, () => true, () => {}, () => paused);
  let elapsed = 0;
  const run = runTrace(t, { samples: 100, timeLimitSec: 1, resolution: "viewport" }, { now: () => now, request: (cb) => ((frame = cb), 1), cancel: () => {} }, (s) => (elapsed = s.elapsedMs));
  const at = (ms: number) => ((now = ms), frame());
  at(0);
  at(400);
  paused = true;
  at(500);
  at(60_000);
  paused = false;
  at(60_100);
  expect(elapsed).toBe(400);
  at(60_700);
  await expect(run.done).resolves.toBe("time");
});

test("a hidden browser tab, which gets no frames, adds no time", () => {
  const doc = new EventTarget();
  vi.stubGlobal("document", doc);
  let n = 0;
  let now = 0;
  let frame = () => {};
  let elapsed = 0;
  const run = runTrace({ get samples() { return n; }, renderSample: () => void n++ }, { samples: 100, timeLimitSec: 100, resolution: "viewport" }, { now: () => now, request: (cb) => ((frame = cb), 1), cancel: () => {} }, (s) => (elapsed = s.elapsedMs));
  const at = (ms: number) => ((now = ms), frame());
  at(0);
  at(400);
  doc.dispatchEvent(new Event("visibilitychange"));
  at(60_000);
  at(60_100);
  expect(elapsed).toBe(500);
  run.stop();
  vi.unstubAllGlobals();
});
