export type FloorLoad<T> = { ok: true; value: T } | { ok: false; error: unknown };

/** Loads every floor; one failure never rejects the rest. Progress = (floors done + byte fractions of the rest) / total.
 *  An unknown size (`total` 0) counts as 0 until the floor lands, so the bar never jumps backwards.
 *  `onReady` fires in url order as soon as a floor and all before it have settled (first url = first reveal). */
export async function loadFloors<T>(
  urls: string[],
  load: (url: string, onBytes: (loaded: number, total: number) => void) => Promise<T>,
  onProgress: (fraction: number) => void,
  onReady?: (index: number, result: FloorLoad<T>) => void,
): Promise<FloorLoad<T>[]> {
  const part = urls.map(() => 0);
  const done: (FloorLoad<T> | undefined)[] = [];
  let next = 0;
  const flush = (i: number, r: FloorLoad<T>) => {
    done[i] = r;
    while (done[next]) {
      const k = next++;
      onReady?.(k, done[k]!);
    }
    return r;
  };
  const report = () => onProgress(urls.length ? part.reduce((a, b) => a + b, 0) / urls.length : 1);
  return Promise.all(
    urls.map((u, i) =>
      load(u, (loaded, total) => {
        part[i] = total > 0 ? Math.min(0.99, loaded / total) : 0;
        report();
      }).then(
        (value): FloorLoad<T> => ((part[i] = 1), report(), flush(i, { ok: true, value })),
        (error): FloorLoad<T> => ((part[i] = 1), report(), flush(i, { ok: false, error })),
      ),
    ),
  );
}
