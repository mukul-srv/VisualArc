"use client";

import { useEffect, useRef, type PointerEvent } from "react";

/** The on-screen movement stick (shown on touch screens, see viewer.css). `onMove(x, y)`: x right,
 *  y forward, each -1..1; it must keep its identity. One finger owns the stick, others are ignored. */
export function WalkStick({ onMove }: { onMove: (x: number, y: number) => void }) {
  const knob = useRef<HTMLElement>(null);
  const finger = useRef<number | null>(null);

  const place = (x: number, y: number) => {
    if (knob.current) knob.current.style.translate = `${x}px ${y}px`;
  };
  const rest = () => {
    finger.current = null;
    place(0, 0);
    onMove(0, 0);
  };
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    if (e.pointerId !== finger.current) return;
    const r = e.currentTarget.getBoundingClientRect();
    const reach = r.width / 2 - (knob.current?.offsetWidth ?? 0) / 2;
    const dx = e.clientX - (r.left + r.width / 2);
    const dy = e.clientY - (r.top + r.height / 2);
    const k = Math.min(1, reach / Math.max(Math.hypot(dx, dy), 1));
    place(dx * k, dy * k);
    onMove((dx * k) / reach, (-dy * k) / reach);
  };
  const lift = (e: PointerEvent) => {
    if (e.pointerId === finger.current) rest();
  };

  // focus lost or the stick removed while held: no release arrives
  useEffect(() => {
    const stop = () => {
      finger.current = null;
      if (knob.current) knob.current.style.translate = "";
      onMove(0, 0);
    };
    window.addEventListener("blur", stop);
    return () => {
      window.removeEventListener("blur", stop);
      stop();
    };
  }, [onMove]);

  return (
    <div
      className="walk-stick"
      role="group"
      aria-label="Walk stick"
      onPointerDown={(e) => {
        if (finger.current !== null) return;
        finger.current = e.pointerId;
        e.currentTarget.setPointerCapture(e.pointerId);
        drag(e);
      }}
      onPointerMove={drag}
      onPointerUp={lift}
      onPointerCancel={lift}
      onLostPointerCapture={lift}
    >
      <i ref={knob} />
    </div>
  );
}
