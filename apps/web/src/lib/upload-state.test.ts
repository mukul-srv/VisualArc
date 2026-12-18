import { expect, test } from "vitest";
import { changeTarget, EMPTY_FORM, NO_TARGET, resetForNewFile, reviewKey, reviewStale } from "./upload-state";

const pid = "a".repeat(32);
const typed = { on: true, target: pid, floorName: "Ground", elevation: "3000" };

test("a new file clears everything typed for the previous one and the project option", () => {
  const r = resetForNewFile(typed, false);
  expect(r.form).toEqual(EMPTY_FORM);
  expect(r.projectName).toBe("");
  expect(r.proj).toEqual(NO_TARGET); // unticked, no stale name or elevation
});

test("a project opened with ?project= stays the target but floor name and elevation reset", () => {
  expect(resetForNewFile(typed, true).proj).toEqual({ on: true, target: pid, floorName: "", elevation: "" });
});

test("changing the target clears the elevation (its default depends on the project) and keeps the floor name", () => {
  const r = changeTarget(typed, { ...typed, target: "b".repeat(32) });
  expect(r.proj).toEqual({ ...typed, target: "b".repeat(32), elevation: "" });
  expect(r.resetConventions).toBe(false); // the other project's conventions are loaded instead
});

test("leaving an existing project drops its conventions; typing a new name does not trigger a reset each key", () => {
  expect(changeTarget(typed, { ...typed, target: "New house" }).resetConventions).toBe(true);
  expect(changeTarget(typed, { ...typed, on: false }).resetConventions).toBe(true);
  const typing = { on: true, target: "Ne", floorName: "", elevation: "" };
  expect(changeTarget(typing, { ...typing, target: "New" })).toEqual({ proj: { ...typing, target: "New", elevation: "" }, resetConventions: false });
});

test("editing other fields changes nothing else", () => {
  const r = changeTarget(typed, { ...typed, floorName: "First", elevation: "6000" });
  expect(r.proj.elevation).toBe("6000");
  expect(r.resetConventions).toBe(false);
});

import { restoredFromCache, uploadKey } from "./upload-state";

test("the upload page is keyed by its query string, and a bfcache restore starts it over", () => {
  expect(uploadKey("")).not.toBe(uploadKey("project=abc"));
  expect(uploadKey("project=abc")).not.toBe(uploadKey("project=def"));
  expect(uploadKey("project=abc")).toBe(uploadKey("project=abc"));
  expect(restoredFromCache({ persisted: true })).toBe(true);
  expect(restoredFromCache({ persisted: false })).toBe(false);
  expect(restoredFromCache({})).toBe(false);
});


import { uploadStep } from "./upload-state";

test("the step line says reading while the upload is checked, building only while generating", () => {
  expect(uploadStep(false, false, false)).toMatch(/^Choose/);
  expect(uploadStep(false, true, false)).toMatch(/^Reading/); // uploading and preflight
  expect(uploadStep(true, false, false)).toMatch(/^Check what we found/);
  expect(uploadStep(true, true, false)).toMatch(/^Building/);
  expect(uploadStep(false, false, true)).toContain("for the new floor");
});

import { targetAfterCreate } from "./upload-state";

test("once a project was created for the upload, a retry joins it instead of creating a second one", () => {
  const typed = { on: true, target: "House", floorName: "Ground", elevation: "" };
  const after = targetAfterCreate(typed, "a".repeat(32));
  expect(after.target).toBe("a".repeat(32)); // an id now, so the form adds a floor instead of creating a project
  expect(after.floorName).toBe("Ground");
});

test("a review is stale once any reviewed input changes", () => {
  const a = { form: { wallHeight: "" }, rows: [], conv: { preset: "aia", mapping: {} }, proj: { on: false } };
  const key = reviewKey(a);
  expect(reviewStale(null, a)).toBe(false);
  expect(reviewStale(key, structuredClone(a))).toBe(false);
  expect(reviewStale(key, { ...a, form: { wallHeight: "3000" } })).toBe(true);
  expect(reviewStale(key, { ...a, conv: { preset: "aia", mapping: { X: "wall" } } })).toBe(true);
});

import { projectErrors } from "./upload-state";

test("project fields are checked before the review opens", () => {
  expect(projectErrors(NO_TARGET)).toEqual([]);
  expect(projectErrors({ on: true, target: "", floorName: "", elevation: "x" })).toHaveLength(3);
  expect(projectErrors({ ...typed, elevation: "" })).toEqual([]);
});

test("a review of one upload is stale for another page of the same form", () => {
  const f = { form: EMPTY_FORM };
  expect(reviewStale(reviewKey({ upload: "a", ...f }), { upload: "b", ...f })).toBe(true);
  expect(reviewStale(reviewKey({ upload: "a", ...f }), { upload: "a", ...f })).toBe(false);
});

import { dropNotice, existingProjectId, isImageFile, needsTrace } from "./upload-intake";

test("the step line carries no count that disagrees with the stepper", () => {
  for (const s of [uploadStep(false, false, false), uploadStep(true, false, false, true), uploadStep(true, true, false)]) expect(s).not.toMatch(/Step \d of/);
});

test("pictures and scanned PDFs are handed to tracing; several dropped files name the one used", () => {
  expect(isImageFile("plan.JPG")).toBe(true);
  expect(isImageFile("plan.dxf")).toBe(false);
  expect(needsTrace("A scan can be traced by hand instead (trace-assist: on the project Floors tab, Trace a floor from an image)")).toBe(true);
  expect(needsTrace("not a PDF")).toBe(false);
  expect(dropNotice([{ name: "a.dxf" }, { name: "b.dxf" }])).toBe("One file at a time: using a.dxf");
  expect(dropNotice([{ name: "a.dxf" }])).toBeNull();
  expect(existingProjectId(" " + "a".repeat(32))).toBe("a".repeat(32));
  expect(existingProjectId("My house")).toBe("");
});
