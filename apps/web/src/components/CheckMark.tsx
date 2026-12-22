import { checkLabel, type CheckState } from "../lib/findings";
import { Hint } from "./Hint";

const WHY = {
  checked: "The model was compared with its drawing and nothing is left to check.",
  to_check: "Places where the model and its drawing may differ. Answer them on the 2D plan.",
  not_checked: "The model has not been compared with its drawing.",
} as const;

/** Whether the model agrees with its drawing, in a few words. `mine`: the reader is the one who answers findings. */
export function CheckMark({ check, mine = true, hint = false }: { check: CheckState; mine?: boolean; hint?: boolean }) {
  return (
    <span className="check-mark" data-status={check.status} data-testid="check-mark" title={hint ? undefined : WHY[check.status]}>
      <span>{checkLabel(check)}</span>
      {check.confirmed > 0 && <span> · {check.confirmed} confirmed by {mine ? "you" : "hand"}</span>}
      {hint && <Hint text={WHY[check.status]} />}
    </span>
  );
}
