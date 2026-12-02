import { beforeEach, expect, test } from "vitest";
import { clearFinishedJobs, finishJob, getJobs, progressJob, resetJobs, startJob } from "./job-store";

beforeEach(resetJobs);

test("a job runs, reports progress and finishes", () => {
  const id = startJob("Save edits");
  progressJob(id, "parsing", 40);
  expect(getJobs()[0]).toMatchObject({ label: "Save edits", stage: "parsing", progress: 40, state: "running" });
  finishJob(id, null);
  expect(getJobs()[0]).toMatchObject({ state: "succeeded", progress: 100 });
});

test("a failed job keeps its error; clearing keeps running jobs only; list is capped, newest first", () => {
  const a = startJob("a");
  const b = startJob("b");
  finishJob(a, "boom");
  expect(getJobs().map((j) => j.label)).toEqual(["b", "a"]);
  expect(getJobs()[1]).toMatchObject({ state: "failed", error: "boom" });
  clearFinishedJobs();
  expect(getJobs().map((j) => j.id)).toEqual([b]);
  for (let i = 0; i < 30; i++) startJob(`j${i}`);
  expect(getJobs()).toHaveLength(20);
});
