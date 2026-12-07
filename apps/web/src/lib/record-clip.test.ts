import { afterEach, expect, test, vi } from "vitest";
import { MAX_MS, pickMime, recordCanvas } from "./record-clip";

class FakeRecorder {
  static supported = ["video/webm"];
  static isTypeSupported = (t: string) => FakeRecorder.supported.includes(t);
  state = "inactive";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public stream: unknown, public opts: { mimeType: string }) {}
  start() { this.state = "recording"; }
  requestData() { this.ondataavailable?.({ data: new Blob(["x"]) }); }
  stop() { this.state = "inactive"; this.ondataavailable?.({ data: new Blob(["x"]) }); this.onstop?.(); }
}
const canvas = () => ({ captureStream: vi.fn(() => ({ getTracks: () => [] })) }) as unknown as HTMLCanvasElement;

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); FakeRecorder.supported = ["video/webm"]; });

test("picks the best supported format", () => {
  FakeRecorder.supported = ["video/webm;codecs=vp9", "video/webm"];
  expect(pickMime(FakeRecorder as never)).toBe("video/webm;codecs=vp9");
  FakeRecorder.supported = ["video/mp4;codecs=avc1", "video/webm"];
  expect(pickMime(FakeRecorder as never)).toBe("video/mp4;codecs=avc1");
  FakeRecorder.supported = [];
  expect(pickMime(FakeRecorder as never)).toBeNull();
});

test("rejects with a clear message when recording is unsupported", async () => {
  vi.stubGlobal("MediaRecorder", undefined);
  await expect(recordCanvas(canvas())).rejects.toThrow(/not supported/);
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  await expect(recordCanvas({} as HTMLCanvasElement)).rejects.toThrow(/not supported/);
  FakeRecorder.supported = [];
  await expect(recordCanvas(canvas())).rejects.toThrow(/no supported format/);
});

test("clamps the length to 20 s and returns the clip", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  let out: unknown = null;
  const p = recordCanvas(canvas(), { ms: 60_000 }).then((c) => (out = c));
  await vi.advanceTimersByTimeAsync(MAX_MS - 1);
  expect(out).toBeNull();
  await vi.advanceTimersByTimeAsync(1);
  await p;
  expect(out).toMatchObject({ mime: "video/webm", ext: "webm" });
});

test("stops early when the signal aborts", async () => {
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  const ctl = new AbortController();
  const p = recordCanvas(canvas(), { signal: ctl.signal });
  ctl.abort();
  expect((await p).blob.size).toBeGreaterThan(0);
});
