"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { loginUrl, me, type User } from "../lib/auth";
import { ConsentGate } from "./ConsentGate";

// Client-side gate: renders children only for a signed-in user, else sends them to
// /login?next=<here>. The API enforces auth itself; this is just the UX redirect.
// Shown when /me cannot be loaded (API down, 5xx): an explanation and a way to try again.
export function RetryNotice({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert">
      <p>Could not check your sign-in: {message}</p>
      <button type="button" onClick={onRetry}>
        Retry
      </button>
    </div>
  );
}

// A share link (the API checks the token), or `?model=` alone: a static file under /models, public anyway.
// `project`/`generation` win over `model` in the viewer, so those still need sign-in.
export function isPublicView(search: string) {
  const q = new URLSearchParams(search);
  return q.has("share") || (q.has("model") && !q.has("project") && !q.has("generation"));
}

// `allowShare`: public views of the page open without sign-in.
export function RequireAuth({ children, onUser, allowShare }: { children: ReactNode; onUser?: (u: User) => void; allowShare?: boolean }) {
  const router = useRouter();
  const [ok, setOk] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (allowShare && isPublicView(window.location.search)) return queueMicrotask(() => setOk(true));
    void me().then((r) => {
      if (r.ok) {
        onUser?.(r);
        setUser(r);
        setOk(true);
      } else if (r.kind === "unauthorized") {
        router.replace(loginUrl(window.location.pathname, window.location.search));
      } else {
        setError(r.message);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-run only on retry
  }, [attempt]);
  if (ok) return <>{children}<ConsentGate user={user} /></>;
  if (error) {
    return (
      <RetryNotice
        message={error}
        onRetry={() => {
          setError(null);
          setAttempt(attempt + 1);
        }}
      />
    );
  }
  return <p role="status" data-loading>Checking sign-in…</p>;
}
