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

test("the cache is bounded: the least recently used URL is asked for again", async () => {
  clearCanonical();
  const f = vi.fn(async () => new Response("{}")) as unknown as typeof fetch;
  for (let i = 0; i < 9; i++) await fetchCanonical(`/u${i}`, f);
  expect(f).toHaveBeenCalledTimes(9);
  await fetchCanonical("/u8", f); // still held
  expect(f).toHaveBeenCalledTimes(9);
  await fetchCanonical("/u0", f); // evicted
  expect(f).toHaveBeenCalledTimes(10);
});
