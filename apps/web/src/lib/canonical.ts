// The canonical JSON of a generation never changes, and the viewer, its furniture staging and the
// provenance panel all read it: one request per URL. Failures are not kept, so a retry asks again.
const cache = new Map<string, Promise<unknown | null>>();

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the consumers read it as untyped JSON
export function fetchCanonical(url: string, f: typeof fetch = fetch): Promise<any | null> {
  let p = cache.get(url);
  if (!p) {
    p = f(url, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((c) => {
        if (c === null) cache.delete(url);
        return c;
      });
    cache.set(url, p);
  }
  return p;
}

/** Another user must not see what this one loaded. */
export const clearCanonical = () => cache.clear();
