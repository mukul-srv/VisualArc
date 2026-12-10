// The canonical JSON of a generation never changes, and the viewer, its furniture staging and the
// provenance panel all read it: one request per URL. Failures are not kept, so a retry asks again.
const MAX = 8;
const cache = new Map<string, Promise<unknown | null>>();

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the consumers read it as untyped JSON
export function fetchCanonical(url: string, f: typeof fetch = fetch): Promise<any | null> {
  let p = cache.get(url);
  if (p) {
    cache.delete(url); // most recently used goes last
    cache.set(url, p);
  }
  if (!p) {
    p = f(url, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((c) => {
        if (c === null) cache.delete(url);
        return c;
      });
    cache.set(url, p);
    if (cache.size > MAX) cache.delete(cache.keys().next().value!); // the oldest goes: a session sees few models at once
  }
  return p;
}

/** Another user must not see what this one loaded. */
export const clearCanonical = () => cache.clear();
