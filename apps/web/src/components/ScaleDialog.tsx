"use client";

import { useEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import type { DrawingScale } from "../lib/api";
import { leaveDialog } from "../lib/leave-dialog";
import { fit, toPlan, toScreen, type OverlayData } from "../lib/overlay";
import { MAX_RATIO, measuredRatio, parseRatio, roundRatio } from "../lib/scale";
import { themeColor } from "../lib/theme-color";
import { Hint } from "./Hint";
import { RatioRow } from "./ScaleFields";

/** The drawing's lines and the ratio they are drawn at; a string says why there is no plan to measure on. */
export type MeasurePlan = { segments: OverlayData["source"]["segments"]; ratio: number } | string;

type Props = {
  current: DrawingScale | null | "mixed";
  suggestion?: number | null;
  busy?: boolean;
  error?: string | null;
  blocked?: string | null; // why the scale cannot be changed right now
  note?: string;
  loadPlan: () => Promise<MeasurePlan>;
  onApply: (ratio: number | null) => void; // null: back to the worked-out scale
  onClose: () => void;
};

const W = 420;
const H = 300;
type Pt = [number, number];

function Measure({ plan, points, setPoints }: { plan: Exclude<MeasurePlan, string>; points: Pt[]; setPoints: (p: Pt[]) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const ends = plan.segments.flatMap((s): Pt[] => [[s.p[0], s.p[1]], [s.p[2], s.p[3]]]);
  const bounds = ends.reduce((b, [x, y]) => ({ minX: Math.min(b.minX, x), minY: Math.min(b.minY, y), maxX: Math.max(b.maxX, x), maxY: Math.max(b.maxY, y) }), { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity });
  const f = fit(bounds, W, H);
  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, W, H);
    ctx.lineWidth = 1;
    ctx.strokeStyle = themeColor("ink-2");
    ctx.beginPath();
    for (const s of plan.segments) {
      ctx.moveTo(...toScreen(f, s.p[0], s.p[1]));
      ctx.lineTo(...toScreen(f, s.p[2], s.p[3]));
    }
    ctx.stroke();
    ctx.strokeStyle = ctx.fillStyle = themeColor("accent");
    ctx.lineWidth = 2;
    ctx.beginPath();
    points.forEach((p, i) => (i ? ctx.lineTo(...toScreen(f, ...p)) : ctx.moveTo(...toScreen(f, ...p))));
    ctx.stroke();
    for (const p of points) ctx.fillRect(toScreen(f, ...p)[0] - 3, toScreen(f, ...p)[1] - 3, 6, 6);
  });
  function pick(e: RPointerEvent<HTMLCanvasElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    const sx = ((e.clientX - r.left) * W) / r.width, sy = ((e.clientY - r.top) * H) / r.height;
    // snap to a line end within 10 px, so a wall or door is measured exactly
    const away = (p: Pt) => Math.hypot(toScreen(f, ...p)[0] - sx, toScreen(f, ...p)[1] - sy);
    const near = ends.reduce((a, b) => (away(b) < away(a) ? b : a), ends[0]);
    const at = away(near) <= 10 ? near : toPlan(f, sx, sy);
    setPoints(points.length === 1 ? [points[0], at] : [at]);
  }
  return <canvas ref={canvas} width={W} height={H} aria-label="Plan to measure on: click two points" onPointerDown={pick} style={{ display: "block", width: "100%", height: "auto", margin: "8px 0", cursor: "crosshair", background: "var(--raised)", border: "1px solid var(--hair-strong)", touchAction: "none" }} />;
}

/** Change the drawing's scale in place: type the ratio, or click two points a known distance apart. */
export function ScaleDialog(p: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const start = p.suggestion ?? (p.current && p.current !== "mixed" && !p.current.units ? p.current.ratio : null);
  const [mode, setMode] = useState<"ratio" | "measure">("ratio");
  const [ratio, setRatio] = useState(start === null ? "" : String(roundRatio(start)));
  const [plan, setPlan] = useState<MeasurePlan | null>(null);
  const [points, setPoints] = useState<Pt[]>([]);
  const [length, setLength] = useState("");
  const [invalid, setInvalid] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    const d = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    d?.showModal();
    return () => {
      alive.current = false;
      d?.close();
      leaveDialog(d);
      opener?.focus?.();
    };
  }, []);

  function measure() {
    setMode("measure");
    setInvalid(null);
    if (plan !== null && typeof plan !== "string") return;
    setPlan(null);
    p.loadPlan()
      .then((r) => alive.current && setPlan(typeof r !== "string" && !r.segments.length ? "There are no lines to measure on." : r))
      .catch(() => alive.current && setPlan("The plan could not be loaded. Close this and try again."));
  }

  function apply() {
    let n: number | null;
    if (mode === "ratio") {
      n = parseRatio(ratio);
      if (n === null) return setInvalid(`Enter the N of 1:N, a number above 0 and at most ${MAX_RATIO}.`);
    } else {
      const real = Number(length);
      n = plan && typeof plan !== "string" && points.length === 2 ? measuredRatio(plan.ratio, points[0], points[1], real) : null;
      if (n === null) {
        // measuredRatio is null for two reasons: same point twice / no length, or a ratio above the maximum
        const distinct = points.length === 2 && (points[0][0] !== points[1][0] || points[0][1] !== points[1][1]);
        return setInvalid(distinct && real > 0 ? `That length gives a scale above 1:${MAX_RATIO}. Enter a smaller real distance, or click points further apart.` : "Click two different points and enter their real distance in mm.");
      }
    }
    setInvalid(null);
    p.onApply(n);
  }

  const alert = invalid ?? p.error ?? p.blocked;
  return (
    <dialog ref={ref} aria-label="Drawing scale" style={{ width: "min(480px, calc(100vw - 24px))" }} onCancel={(e) => p.busy && e.preventDefault()} onClose={() => !ref.current?.open && p.onClose()}>
      <h2>Drawing scale<Hint text="1:100 means 1 unit in the drawing is 100 in the building. 1 uses the sizes as drawn." /></h2>
      <form onSubmit={(e) => { e.preventDefault(); apply(); }}>
        <fieldset disabled={p.busy} style={{ border: "none", padding: 0, margin: 0 }}>
          <RatioRow checked={mode === "ratio"} value={ratio} onPick={() => setMode("ratio")} onChange={(v) => { setMode("ratio"); setRatio(v); }} />
          <br />
          <label><input type="radio" checked={mode === "measure"} onChange={measure} /> Measure a known length</label>
          <Hint text="Measuring needs a pointer. From the keyboard, type the ratio above instead." />
          {mode === "measure" && (
            <div>
              {plan === null && <p role="status">Loading the plan…</p>}
              {typeof plan === "string" && <p role="alert">{plan}</p>}
              {plan && typeof plan !== "string" && (
                <>
                  <Measure plan={plan} points={points} setPoints={setPoints} />
                  <label>Real distance, mm <input inputMode="decimal" size={8} value={length} onChange={(e) => setLength(e.target.value)} /></label>
                  {points.length < 2 && <small> Click {points.length ? "the second point" : "two points"}.</small>}
                </>
              )}
            </div>
          )}
        </fieldset>
        {p.note && <p><small>{p.note}</small></p>}
        {alert && <p role="alert" className="error-text">{alert}</p>}
        {p.busy && <p role="status">Rebuilding…</p>}
        <p style={{ display: "flex", flexWrap: "wrap", gap: 8, justifyContent: "flex-end" }}>
          {p.current && p.current !== "mixed" && p.current.source === "user_provided" && (
            <button type="button" disabled={p.busy || !!p.blocked} onClick={() => p.onApply(null)}>Work it out again</button>
          )}
          <button type="button" disabled={p.busy} onClick={p.onClose}>Cancel</button>
          <button type="submit" data-variant="primary" disabled={p.busy || !!p.blocked}>Apply</button>
        </p>
      </form>
    </dialog>
  );
}
