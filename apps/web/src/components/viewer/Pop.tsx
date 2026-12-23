"use client";

import { useEffect, useId, useRef, useState, useSyncExternalStore, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react";

const EVENT = "va:viewer-pop";
const FOCUSABLE = "button:not(:disabled), a[href], select:not(:disabled), input:not(:disabled), summary";
const TYPING = "input, select, textarea";

/** Phone layout: a narrow window or a touch screen. */
export const COMPACT = "(max-width: 640px), (pointer: coarse)";
export function useCompact(): boolean {
  return useSyncExternalStore(
    (cb) => {
      const mq = window.matchMedia(COMPACT);
      mq.addEventListener("change", cb);
      return () => mq.removeEventListener("change", cb);
    },
    () => window.matchMedia(COMPACT).matches,
    () => false,
  );
}

type Props = {
  label: string; // accessible name of the trigger and of the panel
  trigger: ReactNode;
  triggerProps?: ButtonHTMLAttributes<HTMLButtonElement> & { [data: `data-${string}`]: string | boolean | undefined };
  placement?: "up" | "down";
  align?: "start" | "center" | "end";
  panelRole?: "group" | "dialog";
  lazy?: boolean; // mount the panel only after the first open (it fetches)
  className?: string;
  children: ReactNode;
};

/** A button with a small anchored panel. One panel is open at a time (any other closes); Esc, a click outside or leaving
 *  with Tab closes it. Up and Down walk the controls inside, and focus returns to the button on Esc. The panel stays in
 *  the DOM while closed (hidden), so its state (a half-typed name, an open list) survives. */
export function Pop({ label, trigger, triggerProps, placement = "down", align = "start", panelRole = "group", lazy = false, className, children }: Props) {
  const id = useId();
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState(false);
  const focusFirst = useRef(false);

  const show = (viaKeyboard: boolean) => {
    focusFirst.current = viaKeyboard;
    setSeen(true);
    setOpen(true);
    document.dispatchEvent(new CustomEvent(EVENT, { detail: id }));
  };
  const hide = (back: boolean) => {
    setOpen(false);
    if (back) button.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    if (focusFirst.current) panel.current?.querySelector<HTMLElement>(FOCUSABLE)?.focus();
    focusFirst.current = false;
    const other = (e: Event) => (e as CustomEvent).detail !== id && setOpen(false);
    const outside = (e: PointerEvent) => !wrap.current?.contains(e.target as Node) && setOpen(false);
    // anywhere, not only inside: the focused control may be gone (Create link is replaced by the field)
    const esc = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation(); // not also "leave walk mode"
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("keydown", esc, true);
    document.addEventListener(EVENT, other);
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener(EVENT, other);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", esc, true);
    };
  }, [open, id]);

  const items = () => [...(panel.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])];
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const t = e.target as HTMLElement;
    if (t === button.current && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      show(true);
      return;
    }
    if (!open || !panel.current?.contains(t) || t.matches(TYPING)) return;
    const list = items();
    const at = list.indexOf(t);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: list.length - 1 }[e.key];
    if (to === undefined || !list.length) return;
    e.preventDefault();
    list[(to + list.length) % list.length].focus();
  };

  return (
    <div /* NOSONAR S6848: keys bubble up from the native trigger and panel controls */
      ref={wrap}
      className={`vp vp-${placement} vp-${align}${className ? ` ${className}` : ""}`}
      onKeyDown={onKeyDown}
      onBlur={(e) => open && e.relatedTarget && !wrap.current?.contains(e.relatedTarget as Node) && setOpen(false)}
    >
      <button
        ref={button}
        type="button"
        aria-haspopup={panelRole === "dialog" ? "dialog" : undefined}
        aria-expanded={open}
        aria-label={label}
        {...triggerProps}
        onClick={(e) => (open ? hide(false) : show(e.detail === 0))}
      >
        {trigger}
      </button>
      <div ref={panel} role={panelRole} aria-label={label} className="vp-panel" data-open={open || undefined} hidden={!open} onClick={(e) => (e.target as HTMLElement).closest("[data-close]") && hide(true)}>
        {(!lazy || seen) && children}
      </div>
    </div>
  );
}
