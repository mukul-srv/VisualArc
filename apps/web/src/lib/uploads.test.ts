import { expect, test, vi } from "vitest";
import { deleteUpload, listUploads } from "./uploads";

const reply = (status: number, body?: unknown) =>
  vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status })) as unknown as typeof fetch;

test("listUploads returns the stored uploads", async () => {
  const r = await listUploads(reply(200, { uploads: [{ id: "a", filename: "p.dxf", created_at: "t" }] }));
  expect(r).toMatchObject({ ok: true, uploads: [{ id: "a" }] });
});

test("deleteUpload: removed or already gone is null, a refusal gives the reason", async () => {
  expect(await deleteUpload("a", reply(204))).toBeNull();
  expect(await deleteUpload("a", reply(404, { detail: "unknown upload_id" }))).toBeNull();
  expect(await deleteUpload("a", reply(409, { detail: "in use" }))).toBe("in use");
  expect(await deleteUpload("a", vi.fn(async () => { throw new Error("x"); }) as unknown as typeof fetch)).toMatch(/Try again/);
});
