import { expect, test, vi } from "vitest";
import { gated } from "./pathtrace";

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
