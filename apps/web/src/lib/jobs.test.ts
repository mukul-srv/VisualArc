import { expect, test, vi } from "vitest";
import { addFloorJob, bakeJob, generateJob, saveEditsJob } from "./jobs";
import { getJobs, resetJobs } from "./job-store";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const seq = (...rs: Response[]) => vi.fn(async () => rs.shift()!) as unknown as typeof fetch;

test("polls through stages and resolves with the result", async () => {
  const seen: string[] = [];
  const f = seq(
    json({ job_id: "j" }, 202),
    json({ status: "running", stage: "parsing", progress: 10, error: null, result: null }),
    json({ status: "running", stage: "exporting", progress: 75, error: null, result: null }),
    json({ status: "succeeded", stage: "done", progress: 100, error: null, result: { generation_id: "g", issues: [] } }),
  );
  const r = await generateJob({ upload_id: "u" }, (p) => seen.push(p.stage), f, 0);
  expect(seen).toEqual(["parsing", "exporting", "done"]);
  expect(r).toMatchObject({ ok: true, generation_id: "g" });
});

test("a failed job reports its error; blocking issues map to blocked", async () => {
  const bad = seq(json({ job_id: "j" }, 202), json({ status: "failed", stage: "parsing", progress: 10, error: "boom", result: null }));
  expect(await addFloorJob("p", { upload_id: "u", floor_name: "G" }, undefined, bad, 0)).toMatchObject({ ok: false, kind: "error", message: "boom" });
  const blocked = seq(json({ job_id: "j" }, 202), json({ status: "failed", stage: "building-model", progress: 50, error: "Blocking issues", result: { issues: [{ code: "X" }] } }));
  expect(await generateJob({ upload_id: "u" }, undefined, blocked, 0)).toMatchObject({ ok: false, kind: "blocked", issues: [{ code: "X" }] });
});

test("start failure (viewer 404) is returned as is", async () => {
  const r = await generateJob({ upload_id: "u" }, undefined, seq(json({ detail: "unknown upload_id" }, 404)), 0);
  expect(r).toMatchObject({ ok: false, message: "unknown upload_id" });
});

test("transient poll errors are retried, then the job result is used", async () => {
  const f = seq(
    json({ job_id: "j" }, 202),
    json({ detail: "oops" }, 502),
    json({ detail: "oops" }, 502),
    json({ status: "succeeded", stage: "done", progress: 100, error: null, result: { generation_id: "g", issues: [] } }),
  );
  expect(await generateJob({ upload_id: "u" }, undefined, f, 0)).toMatchObject({ ok: true, generation_id: "g" });
});

test("persistent poll errors fail; 404 fails at once", async () => {
  const many = vi.fn(async (u: RequestInfo | URL) => (String(u).endsWith("/generations") ? json({ job_id: "j" }, 202) : json({}, 502))) as unknown as typeof fetch;
  expect(await generateJob({ upload_id: "u" }, undefined, many, 0)).toMatchObject({ ok: false, kind: "error" });
  const gone = seq(json({ job_id: "j" }, 202), json({ detail: "unknown job" }, 404));
  expect(await generateJob({ upload_id: "u" }, undefined, gone, 0)).toMatchObject({ ok: false, message: "unknown job" });
});

test("saving edits PUTs the full list to the floor's edits URL; a blocking edit comes back with its issues", async () => {
  const f = vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) =>
    init?.method === "PUT" ? json({ job_id: "j" }, 202)
      : json({ status: "failed", stage: "building-model", progress: 50, error: "Blocking issues", result: { issues: [{ code: "opening_exceeds_wall_height" }] } })) as unknown as typeof fetch;
  const r = await saveEditsJob("p1", "floor-0", [{ op: "remove_wall", id: "e1" }], undefined, f, 0);
  const put = (f as unknown as { mock: { calls: [string, RequestInit][] } }).mock.calls[0];
  expect(put[0]).toContain("/api/v1/jobs/projects/p1/floors/floor-0/edits");
  expect(put[1].method).toBe("PUT");
  expect(JSON.parse(put[1].body as string)).toEqual({ edits: [{ op: "remove_wall", id: "e1" }] });
  expect(r).toMatchObject({ ok: false, kind: "blocked", issues: [{ code: "opening_exceeds_wall_height" }] });
});

test("saving edits can name the stored edits it was built on", async () => {
  const f = vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) =>
    init?.method === "PUT" ? json({ job_id: "j" }, 202) : json({ status: "succeeded", stage: "done", progress: 100, result: { version: 2, issues: [] } })) as unknown as typeof fetch;
  await saveEditsJob("p1", "floor-0", [], undefined, f, 0, undefined, ["e1"]);
  const put = (f as unknown as { mock: { calls: [string, RequestInit][] } }).mock.calls[0];
  expect(JSON.parse(put[1].body as string)).toEqual({ edits: [], base: ["e1"] });
});

test("a throwing progress callback rethrows and does not leave the job running", async () => {
  resetJobs();
  const f = seq(json({ job_id: "j" }, 202), json({ status: "running", stage: "parsing", progress: 10, error: null, result: null }));
  await expect(generateJob({ upload_id: "u" }, () => { throw new Error("cb broke"); }, f, 0)).rejects.toThrow("cb broke");
  expect(getJobs()[0]).toMatchObject({ state: "failed", error: "cb broke" });
});

test("a bake the server refuses or fails comes back with its message", async () => {
  for (const [status, detail] of [[413, "file exceeds the 32 MB limit"], [429, "The server is busy"], [503, "not set up"]] as const)
    expect(await bakeJob("g", "k", new ArrayBuffer(4), undefined, seq(json({ detail }, status)), 0)).toMatchObject({ ok: false, message: detail });
  const failed = seq(json({ job_id: "j" }, 202), json({ status: "failed", stage: "baking-day", progress: 15, error: "Baking failed.", result: null }));
  expect(await bakeJob("g", "k", new ArrayBuffer(4), undefined, failed, 0)).toMatchObject({ ok: false, message: "Baking failed." });
});

test("detaching the caller (abort) silences its callback but the job still polls to the end and succeeds", async () => {
  resetJobs();
  const c = new AbortController();
  const seen: string[] = [];
  const f = seq(
    json({ job_id: "j" }, 202),
    json({ status: "running", stage: "parsing", progress: 10, error: null, result: null }),
    json({ status: "succeeded", stage: "done", progress: 100, error: null, result: { generation_id: "g", issues: [] } }),
  );
  const p = generateJob({ upload_id: "u" }, (x) => { seen.push(x.stage); c.abort(); }, f, 0, c.signal);
  expect(await p).toMatchObject({ ok: true, generation_id: "g" });
  expect(seen).toEqual(["parsing"]); // nothing after the detach
  expect(getJobs()[0]).toMatchObject({ state: "succeeded" });
});

test("a job that never finishes times out after 10 minutes with a message that says it may still finish", async () => {
  vi.useFakeTimers();
  try {
    const f = vi.fn(async (u: string) => (String(u).endsWith("/generations") ? json({ job_id: "j" }, 202) : json({ status: "running", stage: "parsing", progress: 10, error: null, result: null }))) as unknown as typeof fetch;
    const p = generateJob({ upload_id: "u" }, undefined, f, 1000);
    await vi.advanceTimersByTimeAsync(10 * 60 * 1000 - 5000);
    const before = (f as unknown as ReturnType<typeof vi.fn>).mock.calls.length;
    expect(before).toBeGreaterThan(100); // still polling just before the limit
    await vi.advanceTimersByTimeAsync(10_000);
    expect(await p).toMatchObject({ ok: false, kind: "error", message: expect.stringContaining("Timed out") });
    const after = (f as unknown as ReturnType<typeof vi.fn>).mock.calls.length;
    await vi.advanceTimersByTimeAsync(60_000);
    expect((f as unknown as ReturnType<typeof vi.fn>).mock.calls.length).toBe(after); // and stopped
  } finally {
    vi.useRealTimers();
  }
});
