"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { deleteAccount, EXPORT_URL, logout, me, MIN_PASSWORD, sendReauthCode, updateProfile, type User } from "../lib/auth";
import { RetryNotice } from "./RequireAuth";
import { ConfirmDialog } from "./ConfirmDialog";
import { Hint } from "./Hint";
import { StoredUploads } from "./StoredUploads";
import styles from "./profile.module.css";

type Msg = { ok: boolean; text: string };

function Note({ m }: { m?: Msg | null }) {
  if (!m) return null;
  return (
    <p role={m.ok ? "status" : "alert"} className={m.ok ? styles.msg : `${styles.msg} ${styles.error}`}>
      {m.text}
    </p>
  );
}

export function ProfileForm() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [name, setName] = useState("");
  const [pw, setPw] = useState({ current: "", next: "" });
  const [msgs, setMsgs] = useState<Record<string, Msg | null>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [proof, setProof] = useState(""); // password, or emailed code for an account with no password
  const [code, setCode] = useState("");
  const setMsg = (k: string, m: Msg | null) => setMsgs((o) => ({ ...o, [k]: m }));
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [asking, setAsking] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    void me().then((r) => {
      if (!r.ok) return setLoadError(r.message);
      setUser(r);
      setName(r.display_name);
    });
  }, [attempt]);

  async function save(key: string, body: Parameters<typeof updateProfile>[0], done: string) {
    if (busy) return;
    setBusy(key);
    setMsg(key, null);
    const r = await updateProfile(body);
    setBusy(null);
    if (r.ok) {
      setUser(r);
      if (body.new_password) {
        setPw({ current: "", next: "" });
        setCode("");
      }
    }
    setMsg(key, { ok: r.ok, text: r.ok ? done : r.message });
  }

  async function emailCode(key: string) {
    setBusy(key);
    const error = await sendReauthCode();
    setBusy(null);
    setMsg(key, { ok: !error, text: error ?? "A code was sent to your email." });
  }

  async function erase(userId: string) {
    setDeleting(true);
    setMsg("delete", null);
    const error = await deleteAccount(user?.has_password ? { password: proof } : { code: proof });
    setDeleting(false);
    if (error) return setMsg("delete", { ok: false, text: error });
    setAsking(false);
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
    <section aria-label="Profile" className={styles.page}>
      <h1>Profile</h1>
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
            void save("name", { display_name: name.trim() }, "Name updated.");
          }}
        >
          <h2>Your name</h2>
          <label>
            Display name
            <input value={name} required maxLength={100} onChange={(e) => { setName(e.target.value); setMsg("name", null); }} />
          </label>
          <button type="submit" disabled={busy !== null}>{busy === "name" ? "Saving…" : "Save name"}</button>
          <Note m={msgs.name} />
        </form>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void save("pw", { current_password: pw.current || undefined, new_password: pw.next, code: code || undefined }, user.has_password ? "Password changed." : "Password set.");
          }}
        >
          <h2>{user.has_password ? "Change password" : "Set a password"}</h2>
          {user.has_password && (
            <label>
              Current password
              <input type="password" autoComplete="current-password" required value={pw.current} onChange={(e) => { setPw({ ...pw, current: e.target.value }); setMsg("pw", null); }} />
            </label>
          )}
          {!user.has_password && (
            <label>
              Code from your email
              <input inputMode="numeric" pattern="\d{6}" maxLength={6} required value={code} onChange={(e) => { setCode(e.target.value); setMsg("pw", null); }} />
              <button type="button" disabled={busy !== null} onClick={() => emailCode("pw")}>Email me a code</button>
            </label>
          )}
          <label>
            New password (min {MIN_PASSWORD} characters)
            <input type="password" autoComplete="new-password" required minLength={MIN_PASSWORD} value={pw.next} onChange={(e) => { setPw({ ...pw, next: e.target.value }); setMsg("pw", null); }} />
          </label>
          <button type="submit" disabled={busy !== null}>{busy === "pw" ? "Saving…" : user.has_password ? "Change password" : "Set password"}</button>
          <Note m={msgs.pw} />
        </form>
        <section>
          <h2>Emails</h2>
          <label>
            <input type="checkbox" checked={user.notify_email ?? true} disabled={busy !== null} onChange={(e) => void save("notify", { notify_email: e.target.checked }, "Saved.")} />
            Email me about my homes
          </label>{" "}
          <Hint text="Invitations, new comments, and work that took a while and is done. Sign-in codes always arrive." />
          <Note m={msgs.notify} />
        </section>
        <section>
          <h2>Your data</h2>
          <a data-button href={EXPORT_URL} download>Download my data</a>
          <span>
            <button type="button" data-variant="danger" onClick={() => { setAsking(true); setProof(""); setMsg("delete", null); }}>Delete account</button>{" "}
            <Hint text="Also withdraws your consent. Drawings you added to other people's projects stay with those projects." />
          </span>
        </section>
        <StoredUploads />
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
        <ConfirmDialog label="Delete account" confirmLabel="Delete account" busy={deleting || !proof} onConfirm={() => erase(user.id)} onCancel={() => setAsking(false)}>
          Delete your account, projects and uploads for good? This cannot be undone.
          <label>
            {user.has_password ? "Your password" : "Code from your email"}
            <input type={user.has_password ? "password" : "text"} autoComplete="off" value={proof} onChange={(e) => { setProof(e.target.value); setMsg("delete", null); }} />
          </label>
          {!user.has_password && <button type="button" onClick={() => emailCode("delete")}>Email me a code</button>}
          <Note m={msgs.delete} />
        </ConfirmDialog>
      )}
    </section>
  );
}
