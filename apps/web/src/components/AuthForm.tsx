"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { MIN_PASSWORD, NOT_VERIFIED, credentialErrors, getProviders, confirmReset, login, me, oauthUrl, register, requestReset, resendCode, safeNext, verifyEmail, type Providers } from "../lib/auth";
import styles from "./auth.module.css";
import { LegalLinks } from "./LegalLinks";
import Wordmark from "./Wordmark";
import { Hint } from "./Hint";

// OAuth callback error codes (?error=) -> text; unknown codes get OAUTH_GENERIC (never echo the URL).
export const OAUTH_ERRORS: Record<string, string> = {
  email_exists: "An account with this email exists. Sign in with your password.",
  no_verified_email: "The provider did not share a verified email address.",
  oauth_failed: "Sign-in with that provider failed. Try again.",
};

export const OAUTH_GENERIC = "Sign-in with that provider did not finish. Try again.";

const LABEL = { github: "GitHub", google: "Google" } as const;

const DEFAULT_NEXT = "/app";
const afterLogin = (n: string | null) => (n ? safeNext(n) : DEFAULT_NEXT);

/** A password input with its own show/hide toggle; `rule` puts the length rule behind a "?". */
function PasswordField({ name, label, autoComplete, minLength, value, onChange, rule }: { name: string; label: string; autoComplete: string; minLength?: number; value: string; onChange: (v: string) => void; rule?: string }) {
  const [show, setShow] = useState(false);
  return (
    <label>
      {label}
      {rule && <Hint text={rule} />}
      <span className={styles.pw}>
        <input name={name} aria-label={label} type={show ? "text" : "password"} autoComplete={autoComplete} required minLength={minLength} value={value} onChange={(e) => onChange(e.target.value)} />
        <button type="button" data-variant="icon" aria-pressed={show} aria-label={show ? "Hide password" : "Show password"} onClick={() => setShow(!show)}>
          <svg className="icon" aria-hidden="true">
            <use href={show ? "#i-eye-off" : "#i-eye"} />
          </svg>
        </button>
      </span>
    </label>
  );
}

// Presentational: provider buttons only for configured providers.
export function AuthFormView(props: {
  mode: "login" | "register";
  providers: Providers;
  next: string;
  errors: string[];
  busy?: boolean;
  onSubmit?: (v: Credentials) => void;
  embedded?: boolean; // inside the landing pop-up: no page frame, and the other form is a tab switch
  onSwitch?: () => void;
  pendingEmail?: string | null; // set: a code was emailed; show the code step instead of the credentials
  onVerify?: (code: string, password: string) => void;
  onResend?: () => void;
  notice?: string;
  resetStage?: "ask" | "code" | null; // forgot-password steps replace the credentials; "code" follows the emailed code
  onForgot?: () => void;
  onResetRequest?: (email: string) => void;
  onResetConfirm?: (code: string, password: string) => void;
  onResetCancel?: () => void;
}) {
  const { mode, providers, next, errors, busy, onSubmit, embedded, onSwitch, pendingEmail, onVerify, onResend, notice, resetStage, onForgot, onResetRequest, onResetConfirm, onResetCancel } = props;
  const [v, setV] = useState({ email: "", password: "", name: "", consent: false });
  const [code, setCode] = useState("");
  const alertRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (errors.length > 0) alertRef.current?.focus(); // keyboard and screen-reader users land on the message
  }, [errors]);
  const title = pendingEmail || resetStage === "code" ? "Check your email" : resetStage === "ask" ? "Reset password" : mode === "login" ? "Log in" : "Create account";
  const other = mode === "login" ? "register" : "login";
  const suffix = next === DEFAULT_NEXT ? "" : `?next=${encodeURIComponent(next)}`;
  const fields = (
    <>
      {errors.length > 0 && (
        <ul role="alert" tabIndex={-1} ref={alertRef} className={styles.errors}>
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
      {resetStage ? (
        <>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (resetStage === "ask") onResetRequest?.(v.email.trim());
              else onResetConfirm?.(code.trim(), v.password);
            }}
          >
            {resetStage === "ask" ? (
              <label>
                Email
                <input name="email" type="email" autoComplete="email" autoFocus /* NOSONAR S9379: the step opens on the user's own action */ required value={v.email} onChange={(e) => setV({ ...v, email: e.target.value })} />
              </label>
            ) : (
              <>
                <label>
                  6-digit code sent to {v.email.trim()}
                  <input name="code" autoFocus /* NOSONAR S9379: the step opens on the user's own action */ inputMode="numeric" autoComplete="one-time-code" pattern="\d{6}" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value)} />
                </label>
                <PasswordField name="new-password" label="New password" autoComplete="new-password" minLength={MIN_PASSWORD} value={v.password} onChange={(password) => setV({ ...v, password })} rule={`At least ${MIN_PASSWORD} characters.`} />
              </>
            )}
            <button type="submit" disabled={busy}>{busy ? "Please wait…" : resetStage === "ask" ? "Send code" : "Reset password"}</button>
          </form>
          {resetStage === "code" && notice && <p role="status">{notice}</p>}
          {resetStage === "code" && <button type="button" data-variant="ghost" disabled={busy} onClick={() => onResetRequest?.(v.email.trim())}>Send a new code</button>}
          <button type="button" data-variant="ghost" onClick={onResetCancel}>Back to log in</button>
        </>
      ) : pendingEmail ? (
        <>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              onVerify?.(code.trim(), v.password);
            }}
          >
            <label>
              6-digit code sent to {pendingEmail}
              <input name="code" autoFocus /* NOSONAR S9379: the step opens on the user's own action */ inputMode="numeric" autoComplete="one-time-code" pattern="\d{6}" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value)} />
            </label>
            <button type="submit" disabled={busy}>{busy ? "Please wait…" : "Verify"}</button>
          </form>
          {notice && <p role="status">{notice}</p>}
          <button type="button" data-variant="ghost" onClick={onResend}>Send a new code</button>
        </>
      ) : (
      <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit?.(v);
        }}
      >
        {mode === "register" && (
          <label>
            Display name (optional)
            <input name="name" autoComplete="name" value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />
          </label>
        )}
        <label>
          Email
          <input name="email" type="email" autoComplete="email" required value={v.email} onChange={(e) => setV({ ...v, email: e.target.value })} />
        </label>
        <PasswordField name="password" label="Password" autoComplete={mode === "login" ? "current-password" : "new-password"} minLength={mode === "register" ? MIN_PASSWORD : undefined} value={v.password} onChange={(password) => setV({ ...v, password })} rule={mode === "register" ? `At least ${MIN_PASSWORD} characters.` : undefined} />
        {mode === "register" && (
          <label className={styles.consent}>
            <input name="consent" type="checkbox" required checked={v.consent} onChange={(e) => setV({ ...v, consent: e.target.checked })} />
            <span>
              I am 18+ and agree to the <a href="/privacy" target="_blank" rel="noopener">Privacy notice</a> and <a href="/terms" target="_blank" rel="noopener">Terms</a>
            </span>
          </label>
        )}
        <button type="submit" disabled={busy}>
          {busy ? "Please wait…" : title}
        </button>
      </form>
      {mode === "login" && onForgot && <button type="button" data-variant="ghost" onClick={onForgot}>Forgot password?</button>}
      {notice && <p role="status">{notice}</p>}
      {(Object.keys(LABEL) as (keyof Providers)[])
        .filter((p) => providers[p])
        .map((p) => (
          <a key={p} data-button className={styles.provider} href={oauthUrl(p, next)}>
            Continue with {LABEL[p]}
          </a>
        ))}
      {(providers.github || providers.google) && (
        <small>
          Continuing with {(Object.keys(LABEL) as (keyof Providers)[]).filter((p) => providers[p]).map((p) => LABEL[p]).join(" or ")} confirms you are 18+ and agree to the{" "}
          <a href="/privacy" target="_blank" rel="noopener">Privacy notice</a> and <a href="/terms" target="_blank" rel="noopener">Terms</a>.
        </small>
      )}
      </>
      )}
      <p>
        {mode === "login" ? "No account? " : "Already registered? "}
        {embedded ? (
          <button type="button" data-variant="ghost" onClick={onSwitch}>{other === "register" ? "Create one" : "Log in"}</button>
        ) : (
          <a href={`/${other}${suffix}`}>{other === "register" ? "Create one" : "Log in"}</a>
        )}
      </p>
    </>
  );
  if (embedded)
    return (
      <div>
        <h2>{title}</h2>
        {fields}
      </div>
    );
  return (
    <div className="paper">
    <main className={`${styles.card} glass`}>
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- full load keeps the landing stylesheet off app pages */}
      <a href="/" className={styles.brand}>
        <Wordmark />
      </a>
      <h1>{title}</h1>
      {fields}
      <LegalLinks newTab />
    </main>
    </div>
  );
}

type Credentials = { email: string; password: string; name: string; consent: boolean };

/** Providers, errors and submit, shared by the /login and /register pages and the landing pop-up. */
export function useAuthForm(mode: "login" | "register", next: string, onDone: (next: string) => void) {
  const [providers, setProviders] = useState<Providers>({ github: false, google: false });
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [resetStage, setResetStage] = useState<"ask" | "code" | null>(null);
  const [resetEmail, setResetEmail] = useState("");

  useEffect(() => {
    void getProviders().then(setProviders);
  }, []);

  async function submit({ email, password, name, consent }: Credentials) {
    const bad = credentialErrors(email, password, mode);
    if (bad.length) return setErrors(bad);
    setBusy(true);
    const r = mode === "login" ? await login(email, password) : await register(email, password, name.trim(), consent);
    setBusy(false);
    if (r.ok && "verify" in r) return askCode(r.email);
    if (r.ok) return onDone(next);
    if (r.message === NOT_VERIFIED) return askCode(email.trim().toLowerCase()); // login re-sent the code
    setErrors([r.message]);
  }

  function askCode(email: string) {
    setErrors([]);
    setNotice("");
    setPendingEmail(email);
  }

  async function verify(code: string, password: string) {
    if (!pendingEmail) return;
    setBusy(true);
    const r = await verifyEmail(pendingEmail, code, password);
    setBusy(false);
    if (r.ok) return onDone(next);
    setErrors([r.message]);
  }

  async function resend() {
    if (!pendingEmail) return;
    setErrors([]);
    const ok = await resendCode(pendingEmail);
    setNotice(ok ? "If the address is registered, a new code is on its way (one per minute)." : "Could not send. Try again.");
  }

  function forgot() {
    setErrors([]);
    setNotice("");
    setResetStage("ask");
  }

  async function resetRequest(email: string) {
    if (credentialErrors(email, "x", "login").length) return setErrors(["Enter a valid email address."]);
    setErrors([]);
    setBusy(true);
    const ok = await requestReset(email);
    setBusy(false);
    if (!ok) return setErrors(["Could not send. Try again."]);
    setResetEmail(email.toLowerCase());
    setNotice("If the address is registered, a new code is on its way.");
    setResetStage("code");
  }

  async function resetConfirm(code: string, password: string) {
    if (password.length < MIN_PASSWORD) return setErrors([`Password must be at least ${MIN_PASSWORD} characters.`]);
    setBusy(true);
    const err = await confirmReset(resetEmail, code, password);
    setBusy(false);
    if (err) return setErrors([err]);
    setErrors([]);
    setResetStage(null);
    setNotice("Password updated. Log in with it.");
  }

  const resetCancel = () => {
    setErrors([]);
    setResetStage(null);
  };

  return { providers, errors, setErrors, busy, submit, pendingEmail, verify, resend, notice, resetStage, forgot, resetRequest, resetConfirm, resetCancel };
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [next, setNext] = useState(DEFAULT_NEXT);
  const { providers, errors, setErrors, busy, submit, pendingEmail, verify, resend, notice, resetStage, forgot, resetRequest, resetConfirm, resetCancel } = useAuthForm(mode, next, (n) => router.replace(n));

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read once from the URL
    setNext(afterLogin(q.get("next")));
    const oauthError = q.get("error");
    if (oauthError) setErrors([Object.hasOwn(OAUTH_ERRORS, oauthError) ? OAUTH_ERRORS[oauthError] : OAUTH_GENERIC]);
    // already signed in: nothing to do here
    me().then((r) => r.ok && router.replace(afterLogin(q.get("next")))).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps -- run once on mount
  }, []);

  return <AuthFormView mode={mode} providers={providers} next={next} errors={errors} busy={busy} onSubmit={submit} pendingEmail={pendingEmail} onVerify={verify} onResend={resend} notice={notice} resetStage={resetStage} onForgot={forgot} onResetRequest={resetRequest} onResetConfirm={resetConfirm} onResetCancel={resetCancel} />;
}
