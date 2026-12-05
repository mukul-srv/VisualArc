import { useEffect, useState } from "react";

/** Keeps a closed element mounted for `ms` so it can animate out. While `closing`, the caller must make it
 *  inert and aria-hidden, so it never takes input or is announced. */
export function useExit(open: boolean, ms: number) {
  const [kept, setKept] = useState(open);
  if (open && !kept) setKept(true);
  useEffect(() => {
    if (open || !kept) return;
    const t = setTimeout(() => setKept(false), ms);
    return () => clearTimeout(t);
  }, [open, kept, ms]);
  return { mounted: open || kept, closing: !open && kept };
}
