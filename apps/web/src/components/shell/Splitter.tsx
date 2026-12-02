"use client";

import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import styles from "./shell.module.css";

export const STEP = 16;
export const clampSize = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));

/** Next size for a key press, or null when the key does not resize. `sign` is as in Splitter: -1 when the pane lies after the
 *  separator (moving the separator right/down shrinks it), so the arrow that moves the separator toward the pane grows it. */
export function sizeForKey(key: string, value: number, min: number, max: number, orientation: "vertical" | "horizontal", sign: 1 | -1 = 1): number | null {
  const [less, more] = orientation === "vertical" ? ["ArrowLeft", "ArrowRight"] : ["ArrowUp", "ArrowDown"];
  if (key === less) return clampSize(value - sign * STEP, min, max);
  if (key === more) return clampSize(value + sign * STEP, min, max);
  if (key === "Home") return min;
  if (key === "End") return max;
  return null;
}

/** Draggable and keyboard-resizable divider. `sign` is +1 when moving right/down grows the pane, -1 when it shrinks it. */
export function Splitter(props: { label: string; value: number; min: number; max: number; onChange: (v: number) => void; orientation?: "vertical" | "horizontal"; sign?: 1 | -1 }) {
  const { label, value, min, max, onChange, orientation = "vertical", sign = 1 } = props;
  const start = useRef<{ at: number; value: number } | null>(null);
  const pos = (e: PointerEvent) => (orientation === "vertical" ? e.clientX : e.clientY);
  const onKeyDown = (e: KeyboardEvent) => {
    const next = sizeForKey(e.key, value, min, max, orientation, sign);
    if (next === null) return;
    e.preventDefault();
    onChange(next);
  };
  return (
    <div
      role="separator"
      tabIndex={0}
      aria-label={label}
      aria-orientation={orientation}
      aria-valuenow={value}
      aria-valuemin={min}
      aria-valuemax={max}
      className={orientation === "vertical" ? styles.splitV : styles.splitH}
      onKeyDown={onKeyDown}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        start.current = { at: pos(e), value };
      }}
      onPointerMove={(e) => {
        if (start.current) onChange(clampSize(start.current.value + sign * (pos(e) - start.current.at), min, max));
      }}
      onPointerUp={() => (start.current = null)}
      onPointerCancel={() => (start.current = null)}
    />
  );
}
