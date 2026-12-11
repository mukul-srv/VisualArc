import { count } from "../lib/project";
import { scaleHow, scaleLabel } from "../lib/scale";
import type { DrawingScale } from "../lib/api";
import { Hint } from "./Hint";

/** One quiet line saying what was understood from the drawing; the how sits behind "?". */
export function DetectedChip({ floors, walls, scale, needsScale, onChange }: { floors: number; walls?: number; scale: DrawingScale | null | "mixed"; needsScale?: boolean; onChange?: () => void }) {
  const parts = [count(floors, "floor"), needsScale ? "scale needed" : scaleLabel(scale), ...(walls === undefined ? [] : [count(walls, "wall")])];
  return (
    <div className="detected">
      <span role="status" aria-label="Detected">Detected: {parts.join(" · ")}</span>
      <Hint text={needsScale ? "The drawing looks like a sheet and its real size is not certain, so nothing is built until the scale is set." : scaleHow(scale)} />
      {onChange && <button type="button" data-variant="ghost" data-size="s" aria-label="Change scale" onClick={onChange}>· {needsScale ? "set" : "change"}</button>}
    </div>
  );
}
