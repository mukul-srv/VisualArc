import { expect, test } from "vitest";
import { jobStatus } from "./BottomPanel";

const j = (o: Partial<Parameters<typeof jobStatus>[0][number]>) => ({ id: 1, label: "Save plan edits", stage: "parsing", progress: 30, state: "running" as const, error: null, ...o });

test("status shows the newest running job with its stage label", () => {
  expect(jobStatus([j({ id: 2, stage: "exporting", progress: 80 }), j({})])).toBe("Save plan edits: Exporting the 3D model (80%)");
});
test("status is null when nothing runs", () => {
  expect(jobStatus([])).toBeNull();
  expect(jobStatus([j({ state: "succeeded" })])).toBeNull();
});
