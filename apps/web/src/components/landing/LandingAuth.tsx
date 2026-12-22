"use client";

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { me } from "@/lib/auth";
import { AuthFormView, useAuthForm } from "../AuthForm";
import styles from "./landing-auth.module.css";

const MODES = [["login", "Log in"], ["register", "Create account"]] as const;
type Mode = (typeof MODES)[number][0];
// a full load: the landing stylesheet is global and must not follow into the app
// eslint-disable-next-line @next/next/no-location-assign-relative-destination -- deliberate full load, see above
const toApp = () => window.location.assign("/app");

export const otherMode = (m: Mode): Mode => (m === "login" ? "register" : "login");
/** Keys that would scroll the page behind the open pop-up. Controls keep their own arrows, space and Home/End. */
export const blocksScrollKey = (key: string, ownControl: boolean) =>
  key === "PageUp" || key === "PageDown" || (!ownControl && ["Home", "End", " ", "ArrowUp", "ArrowDown"].includes(key));

function Panel({ mode, onSwitch }: { mode: Mode; onSwitch: () => void }) {
  const f = useAuthForm(mode, "/app", toApp);
  return <AuthFormView embedded mode={mode} providers={f.providers} next="/app" errors={f.errors} busy={f.busy} onSubmit={f.submit} onSwitch={onSwitch} pendingEmail={f.pendingEmail} onVerify={f.verify} onResend={f.resend} notice={f.notice} resetStage={f.resetStage} onForgot={f.forgot} onResetRequest={f.resetRequest} onResetConfirm={f.resetConfirm} onResetCancel={f.resetCancel} />;
}

/** The landing header's account control (static markup): "Dashboard" when signed in, else it opens the pop-up.
 *  Without script it stays a plain link to /login. */
export default function LandingAuth() {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<Mode>("login");
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLAnchorElement | null>(null);

  useEffect(() => {
    const link = document.querySelector<HTMLAnchorElement>(".head-auth");
    if (!link) return;
    trigger.current = link;
    let live = true;
    const click = (e: MouseEvent) => {
      if (link.dataset.auth !== "out") return;
      e.preventDefault();
      setMode("login");
      setOpen(true);
      dialog.current?.showModal(); // reopened while still fading out: it is mounted, so the effect will not run
    };
    link.addEventListener("click", click);
    void me((url, init) => fetch(url, { ...init, signal: AbortSignal.timeout(3000) }))
      .then((r) => r.ok)
      .catch(() => false)
      .then((signedIn) => {
        if (!live) return;
        if (signedIn) {
          link.textContent = "Dashboard";
          link.href = "/app";
        }
        link.dataset.auth = signedIn ? "in" : "out";
      });
    return () => {
      live = false;
      link.removeEventListener("click", click);
    };
  }, []);

  useEffect(() => {
    if (open) dialog.current?.showModal();
  }, [open]);

  // While the pop-up is open the page behind must not scroll (wheel, touch or keys).
  useEffect(() => {
    if (!open) return;
    const html = document.documentElement;
    const before = html.style.overflow;
    html.style.overflow = "hidden";
    const block = (e: globalThis.KeyboardEvent) => {
      const t = e.target as HTMLElement;
      const own = t.closest("input, textarea, select, button, a, [role=tab]");
      if (blocksScrollKey(e.key, !!own)) e.preventDefault();
    };
    document.addEventListener("keydown", block);
    return () => {
      html.style.overflow = before;
      document.removeEventListener("keydown", block);
    };
  }, [open]);

  const close = () => dialog.current?.close(); // the exit transition plays on the way out (CSS allow-discrete)
  const pick = (m: Mode) => {
    setMode(m);
    document.getElementById(`account-tab-${m}`)?.focus();
  };
  const keys = (e: KeyboardEvent) => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") pick(otherMode(mode));
  };
  if (!open) return null; // nothing on the server or before the first click
  return createPortal(
    <dialog
      ref={dialog}
      className={styles.dialog}
      aria-label="Log in or sign up"
      onClick={(e) => e.target === dialog.current && close()}
      onClose={() => {
        trigger.current?.focus();
        setTimeout(() => !dialog.current?.open && setOpen(false), 200); // keep the content until it has faded
      }}
    >
      <div className={styles.card}>
        <button type="button" data-variant="icon" aria-label="Close" className={styles.close} onClick={close}>
          <svg className="icon" aria-hidden="true">
            <use href="#i-close" />
          </svg>
        </button>
        <div role="tablist" tabIndex={-1} aria-label="Account" data-segmented className={styles.tabs} onKeyDown={keys}>
          {MODES.map(([m, label]) => (
            <button key={m} type="button" role="tab" id={`account-tab-${m}`} aria-selected={mode === m} aria-controls="account-panel" tabIndex={mode === m ? 0 : -1} onClick={() => setMode(m)}>
              {label}
            </button>
          ))}
        </div>
        <div role="tabpanel" id="account-panel" aria-labelledby={`account-tab-${mode}`}>
          <Panel key={mode} mode={mode} onSwitch={() => pick(otherMode(mode))} />
        </div>
      </div>
    </dialog>,
    document.body,
  );
}
