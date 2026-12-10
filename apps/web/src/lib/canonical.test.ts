import { expect, test, vi } from "vitest";
import { clearCanonical, fetchCanonical } from "./canonical";

test("one request per URL, shared by every reader; a failure is asked again; clear forgets all", async () => {
  clearCanonical();
  const f = vi.fn(async () => new Response(JSON.stringify({ a: 1 }))) as unknown as typeof fetch;
  const [x, y] = await Promise.all([fetchCanonical("/u", f), fetchCanonical("/u", f)]);
  expect(x).toEqual({ a: 1 });
  expect(y).toBe(x);
  expect(f).toHaveBeenCalledTimes(1);
  const bad = vi.fn(async () => new Response("no", { status: 500 })) as unknown as typeof fetch;
  expect(await fetchCanonical("/bad", bad)).toBeNull();
  await fetchCanonical("/bad", bad);
  expect(bad).toHaveBeenCalledTimes(2);
  clearCanonical();
  await fetchCanonical("/u", f);
  expect(f).toHaveBeenCalledTimes(2);
});
