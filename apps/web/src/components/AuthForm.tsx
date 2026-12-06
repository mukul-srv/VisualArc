"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { credentialErrors, getProviders, login, me, oauthUrl, register, safeNext, type Providers } from "../lib/auth";
import styles from "./auth.module.css";
import Wordmark from "./Wordmark";

// OAuth callback error codes (?error=) -> text; anything else is shown as given.
export const OAUTH_ERRORS: Record<string, string> = {
  email_exists: "An account with this email exists. Sign in with your password.",
  no_verified_email: "The provider did not share a verified email address.",
};

const LABEL = { github: "GitHub", google: "Google" } as const;

const DEFAULT_NEXT = "/app";
const afterLogin = (n: string | null) => (n ? safeNext(n) : DEFAULT_NEXT);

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
}) {
  const { mode, providers, next, errors, busy, onSubmit, embedded, onSwitch } = props;
  const [v, setV] = useState({ email: "", password: "", name: "" });
  const alertRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (errors.length > 0) alertRef.current?.focus(); // keyboard and screen-reader users land on the message
  }, [errors]);
  const title = mode === "login" ? "Log in" : "Create account";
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
        <label>
          Password
          <input
            name="password"
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            required
            minLength={mode === "register" ? 10 : undefined}
            aria-describedby={mode === "register" ? "password-rule" : undefined}
            value={v.password}
            onChange={(e) => setV({ ...v, password: e.target.value })}
          />
        </label>
        {mode === "register" && <small id="password-rule">At least 10 characters.</small>}
        <button type="submit" disabled={busy}>
          {busy ? "Please wait…" : title}
        </button>
      </form>
      {(Object.keys(LABEL) as (keyof Providers)[])
        .filter((p) => providers[p])
        .map((p) => (
          <a key={p} data-button className={styles.provider} href={oauthUrl(p, next)}>
            Continue with {LABEL[p]}
          </a>
        ))}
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
    </main>
    </div>
  );
}

type Credentials = { email: string; password: string; name: string };

/** Providers, errors and submit, shared by the /login and /register pages and the landing pop-up. */
export function useAuthForm(mode: "login" | "register", next: string, onDone: (next: string) => void) {
  const [providers, setProviders] = useState<Providers>({ github: false, google: false });
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getProviders().then(setProviders);
  }, []);

  async function submit({ email, password, name }: Credentials) {
    const bad = credentialErrors(email, password, mode);
    if (bad.length) return setErrors(bad);
    setBusy(true);
    const r = mode === "login" ? await login(email, password) : await register(email, password, name.trim());
    if (r.ok) return onDone(next);
    setBusy(false);
    setErrors([r.message]);
  }

  return { providers, errors, setErrors, busy, submit };
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [next, setNext] = useState(DEFAULT_NEXT);
  const { providers, errors, setErrors, busy, submit } = useAuthForm(mode, next, (n) => router.replace(n));

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read once from the URL
    setNext(afterLogin(q.get("next")));
    const oauthError = q.get("error");
    if (oauthError) setErrors([OAUTH_ERRORS[oauthError] ?? oauthError]);
    // already signed in: nothing to do here
    me().then((r) => r.ok && router.replace(afterLogin(q.get("next")))).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps -- run once on mount
  }, []);

  return <AuthFormView mode={mode} providers={providers} next={next} errors={errors} busy={busy} onSubmit={submit} />;
}
