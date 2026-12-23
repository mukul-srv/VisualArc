import { send, type Result } from "./api";

type Fetch = typeof fetch;
export type User = { id: string; email: string; display_name: string; has_password: boolean; notify_email?: boolean; consent_current?: boolean };
export type Providers = { github: boolean; google: boolean };
export const MIN_PASSWORD = 10; // mirrors the API rule; the API is the authority

// Same-site relative paths only, so `?next=` cannot send the user off-site.
// Control chars and backslashes are stripped or rewritten by browsers ("/\t/evil.com" -> "//evil.com"), so reject them, then
// resolve against a dummy origin and keep the result only if it stayed on it.
export const safeNext = (next: string | null | undefined): string => {
  if (!next || !next.startsWith("/") || /[\u0000-\u001f\u007f\\]/.test(next)) return "/";
  try {
    const u = new URL(next, "http://x");
    return u.origin === "http://x" ? u.pathname + u.search + u.hash : "/";
  } catch {
    return "/"; // "//", "//[", "//:" are not valid URLs
  }
};

export const loginUrl = (pathname: string, search = ""): string => {
  const next = safeNext(pathname + search);
  return next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
};

export const oauthUrl = (provider: keyof Providers, next: string): string =>
  `/api/v1/auth/oauth/${provider}/login?next=${encodeURIComponent(safeNext(next))}`;

const call = (path: string, method: string, body: unknown, f: Fetch) =>
  f(`/api/v1/auth${path}`, {
    method,
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const login = (email: string, password: string, f: Fetch = fetch) =>
  send<User>(() => call("/login", "POST", { email, password }, f));

// With email verification on, register answers 202 `{verify, email}` (no session yet) instead of the user.
export type Registered = User | { verify: true; email: string };

export const register = (email: string, password: string, display_name: string, consent: boolean, f: Fetch = fetch) =>
  send<Registered>(() => call("/register", "POST", { email, password, consent, ...(display_name ? { display_name } : {}) }, f));

// The password goes along again: the one who proves the mailbox sets it, whoever started the sign-up.
export const verifyEmail = (email: string, code: string, password: string, f: Fetch = fetch) =>
  send<User>(() => call("/verify", "POST", { email, code, password }, f));

export const resendCode = async (email: string, f: Fetch = fetch) => {
  try {
    return (await call("/resend", "POST", { email }, f)).ok;
  } catch {
    return false;
  }
};

// Reset answers 204 either way; the request step never reveals whether the address exists.
export const requestReset = async (email: string, f: Fetch = fetch) => {
  try {
    return (await call("/reset/request", "POST", { email }, f)).ok;
  } catch {
    return false;
  }
};

// Error message, or null when the password was changed.
export const confirmReset = async (email: string, code: string, new_password: string, f: Fetch = fetch): Promise<string | null> => {
  try {
    const res = await call("/reset", "POST", { email, code, new_password }, f);
    if (res.ok) return null;
    const detail = (await res.json().catch(() => null))?.detail;
    return typeof detail === "string" ? detail : "Could not reset the password. Check the code and try again.";
  } catch {
    return "Cannot reach the API. Is the backend running?";
  }
};

export const NOT_VERIFIED = "email_not_verified"; // login's 403 detail

// The API answers 200 `null` to anonymous visitors (no console 401), so map it back to "unauthorized" for callers.
export const me = async (f: Fetch = fetch): Promise<Result<User>> => {
  const r = await send<User>(() => f("/api/v1/auth/me", { credentials: "include" }));
  return r.ok && !r.id ? { ok: false, kind: "unauthorized", message: "not authenticated", issues: [] } : r;
};

// Records consent to the notice version the API holds now (asked again after the notice changes).
export const acceptConsent = (f: Fetch = fetch) => send<User>(() => call("/consent", "POST", { consent: true }, f));

export const logout = async (f: Fetch = fetch) => {
  try {
    await call("/logout", "POST", undefined, f);
  } catch {
    /* offline: the redirect to /login still happens, the cookie expires server-side */
  }
};

export const updateProfile = (
  body: { display_name?: string; current_password?: string; new_password?: string; code?: string; notify_email?: boolean },
  f: Fetch = fetch,
) => send<User>(() => call("/profile", "PATCH", body, f));

export const EXPORT_URL = "/api/v1/auth/export";

// 204 has no body, so this answers with an error message or null.
export type Reauth = { password?: string; code?: string };

export const deleteAccount = async (proof: Reauth, f: Fetch = fetch): Promise<string | null> => {
  try {
    const res = await call("/account", "DELETE", proof, f);
    if (res.ok) return null;
    const detail = (await res.json().catch(() => null))?.detail;
    return typeof detail === "string" ? detail : "Could not delete the account. Try again.";
  } catch {
    return "Could not delete the account. Try again.";
  }
};

// Emails a confirmation code to an account that has no password; null on success, else a message.
export const sendReauthCode = async (f: Fetch = fetch): Promise<string | null> => {
  try {
    const res = await call("/reauth/code", "POST", undefined, f);
    if (res.ok) return null;
    return res.status === 429 ? "Too many requests. Try again in a minute." : "Could not send the code. Try again.";
  } catch {
    return "Could not send the code. Try again.";
  }
};

export const getProviders = async (f: Fetch = fetch): Promise<Providers> => {
  try {
    const res = await f("/api/v1/auth/providers", { credentials: "include" });
    if (res.ok) return await res.json();
  } catch {
    /* API down: show no OAuth buttons */
  }
  return { github: false, google: false };
};

// Client-side form checks (instant feedback only; the API re-validates).
export const credentialErrors = (email: string, password: string, mode: "login" | "register"): string[] => {
  const errors: string[] = [];
  if (!/^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$/.test(email.trim())) errors.push("Enter a valid email address.");
  if (!password) errors.push("Enter your password.");
  else if (mode === "register" && password.length < MIN_PASSWORD)
    errors.push(`Password must be at least ${MIN_PASSWORD} characters.`);
  return errors;
};
