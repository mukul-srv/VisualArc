"use client";

import { useEffect, useRef, useState } from "react";
import { planPreview, type Preview } from "../lib/preview";
import styles from "./dashboard.module.css";

/** The user's own plan linework, fetched when the sheet scrolls into view. Never a placeholder picture. */
export function PlanPreview({ projectId, version, floors }: { projectId: string; version: number; floors: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [got, setGot] = useState<Preview | null | undefined>(undefined);
  useEffect(() => {
    if (!floors) return;
    let live = true;
    const seen = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting) return;
      seen.disconnect();
      planPreview(projectId, version).then((p) => live && setGot(p));
    });
    seen.observe(box.current!);
    return () => {
      live = false;
      seen.disconnect();
    };
  }, [projectId, version, floors]);
  return (
    <div ref={box} className={styles.preview}>
      {got ? (
        <svg viewBox={got.viewBox} aria-hidden="true" style={{ strokeWidth: got.size / 260 }}>
          <path d={got.walls} pathLength={1} />
          <path d={got.openings} className={styles.openings} />
        </svg>
      ) : (
        (got === null || !floors) && <span>No plan to show</span>
      )}
    </div>
  );
}
