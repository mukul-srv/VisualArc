"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { deleteAccount, EXPORT_URL, logout, me, MIN_PASSWORD, updateProfile, type User } from "../lib/auth";
import { RetryNotice } from "./RequireAuth";
import { ConfirmDialog } from "./ConfirmDialog";
import { Hint } from "./Hint";
import styles from "./profile.module.css";

export function ProfileForm() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [name, setName] = useState("");
  const [pw, setPw] = useState({ current: "", next: "" });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [asking, setAsking] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    me().then((r) => {
      if (!r.ok) return setLoadError(r.message);
      setUser(r);
      setName(r.display_name);
    });
  }, [attempt]);

  async function save(body: Parameters<typeof updateProfile>[0], done: string) {
    const r = await updateProfile(body);
    if (r.ok) {
      setUser(r);
      setPw({ current: "", next: "" });
    }
    setMsg({ ok: r.ok, text: r.ok ? done : r.message });
  }

  async function erase(userId: string) {
    setDeleting(true);
    const error = await deleteAccount();
    setDeleting(false);
    setAsking(false);
    if (error) return setMsg({ ok: false, text: error });
    // this browser's copy of the preferences kept under the account (theme stays)
    Object.keys(localStorage).filter((k) => k.includes(userId)).forEach((k) => localStorage.removeItem(k));
    window.location.assign(window.location.origin); // a full load: nothing of the signed-out app stays in memory
  }

  if (!user && loadError) {
    return (
      <RetryNotice
        message={loadError}
        onRetry={() => {
          setLoadError(null);
          setAttempt(attempt + 1);
        }}
      />
    );
  }
  if (!user) return <p role="status">Loading…</p>;
  return (
    <main className={styles.page}>
      <h1>Profile</h1>
      {msg && (
        <p role={msg.ok ? "status" : "alert"} className={msg.ok ? styles.msg : `${styles.msg} ${styles.error}`}>
          {msg.text}
        </p>
      )}
      <div className={styles.identity}>
        <span className={styles.face} aria-hidden="true">{(user.display_name || user.email).charAt(0).toUpperCase()}</span>
        <p className={styles.name}>{user.display_name}</p>
        <p>Signed in as {user.email}</p>
        <dl>
          <dt>Sign-in method</dt>
          <dd>{user.has_password ? "Email and password" : "External account, no password set"}</dd>
        </dl>
      </div>
      <div className={styles.sections}>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            save({ display_name: name.trim() }, "Name updated.");
          }}
        >
          <h2>Your name</h2>
          <label>
            Display name
            <input value={name} required maxLength={100} onChange={(e) => setName(e.target.value)} />
          </label>
          <button type="submit">Save name</button>
        </form>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            save({ current_password: pw.current || undefined, new_password: pw.next }, "Password changed.");
          }}
        >
          <h2>Change password</h2>
          {user.has_password && (
            <label>
              Current password
              <input type="password" autoComplete="current-password" required value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
            </label>
          )}
          <label>
            New password (min {MIN_PASSWORD} characters)
            <input type="password" autoComplete="new-password" required minLength={MIN_PASSWORD} value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
          </label>
          <button type="submit">Change password</button>
        </form>
        <section>
          <h2>Your data</h2>
          <a data-button href={EXPORT_URL} download>Download my data</a>
          <span>
            <button type="button" data-variant="danger" onClick={() => setAsking(true)}>Delete account</button>{" "}
            <Hint text="Also withdraws your consent. Drawings you added to other people's projects stay with those projects." />
          </span>
        </section>
        <section className={styles.end}>
          <h2>This session</h2>
          <button
            type="button"
            onClick={async () => {
              await logout();
              router.replace("/login");
            }}
          >
            Log out
          </button>
        </section>
      </div>
      {asking && (
        <ConfirmDialog label="Delete account" confirmLabel="Delete account" busy={deleting} onConfirm={() => erase(user.id)} onCancel={() => setAsking(false)}>
          Delete your account, projects and uploads for good? This cannot be undone.
        </ConfirmDialog>
      )}
    </main>
  );
}
