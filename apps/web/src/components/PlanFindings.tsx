import { useEffect, useRef, type RefObject } from "react";
import { ignoreOp, type Answer, type CheckState, type Finding } from "../lib/findings";
import { toScreen, type Fit } from "../lib/overlay";
import { nextId, type EditOp } from "../lib/plan-edit";
import { CheckMark } from "./CheckMark";

/** The numbered marks on the plan, one per open finding; the numbers are those of the list. */
export function FindingPins({ open, view, size, sel, onSel }: { open: Finding[]; view: Fit; size: { w: number; h: number }; sel: number | null; onSel: (i: number) => void }) {
  return open.map((f, i) => {
    if (!f.position) return null;
    const [x, y] = toScreen(view, f.position[0], f.position[1]);
    if (x < 0 || y < 0 || x > size.w || y > size.h) return null; // zoomed or panned out of sight
    return (
      <button key={i} type="button" className="finding-pin" aria-pressed={sel === i} aria-label={`Finding ${i + 1}: ${f.message}`} title={f.message}
        style={{ left: `${(x / size.w) * 100}%`, top: `${(y / size.h) * 100}%` }} onClick={() => onSel(i)}>{i + 1}</button>
    );
  });
}

type Props = {
  check: CheckState; open: Finding[]; confirmed: Finding[]; answers: Answer[][]; // answers[i] fits open[i]
  allOps: EditOp[]; sel: number | null; onSel: (i: number) => void;
  onAnswer: (ops: EditOp[]) => void; onUndo: (id: string) => void;
  dirty: boolean; busy: boolean; region: RefObject<HTMLElement | null>;
};

/** The status and what to answer: each answer saves at once, so it waits for unsaved edits. */
export function FindingsList({ check, open, confirmed, answers, allOps, sel, onSel, onAnswer, onUndo, dirty, busy, region }: Props) {
  const items = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (sel !== null) items.current?.children[sel]?.scrollIntoView({ block: "nearest" });
  }, [sel]);
  const off = busy || dirty;
  return (
    <section ref={region} tabIndex={-1} aria-label="Drawing check" className="findings">
      <CheckMark check={check} hint />
      {dirty && open.length > 0 && <small>Save your changes to answer.</small>}
      {open.length > 0 && (
        <ol ref={items}>
          {open.map((f, i) => (
            <li key={i} data-selected={sel === i || undefined}>
              <button type="button" className="finding-text" aria-pressed={sel === i} onClick={() => onSel(i)}><b>{i + 1}</b><span>{f.message}</span></button>
              <div role="group" aria-label={`Answer finding ${i + 1}`}>
                {answers[i].length > 0 && <small>Make it</small>}
                {answers[i].map((a) => <button key={a.label} type="button" data-size="s" disabled={off} onClick={() => onAnswer(a.ops)}>{a.label}</button>)}
                <button type="button" data-size="s" data-variant="ghost" disabled={off} onClick={() => onAnswer([ignoreOp(nextId(allOps), f)])}>Ignore</button>
              </div>
            </li>
          ))}
        </ol>
      )}
      {confirmed.length > 0 && (
        <details>
          <summary>{confirmed.length} confirmed by you</summary>
          <ul>
            {confirmed.map((f) => (
              <li key={f.confirmed_by}>
                <span>{f.message}</span>
                <button type="button" data-size="s" data-variant="ghost" disabled={off} aria-label={`Undo: ${f.message}`} onClick={() => onUndo(f.confirmed_by!)}>Undo</button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
