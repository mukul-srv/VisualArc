"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { acceptConsent, logout, type User } from "../lib/auth";

/** Asks a signed-in user to agree again after the privacy notice or terms changed (the API says `consent_current: false`).
 *  A modal that cannot be dismissed: the only ways out are agreeing or leaving the page. Same wording as sign-up. */
export function ConsentDialog({ busy, error, onAccept }: { busy: boolean; error: string | null; onAccept: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const router = useRouter();
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-label="Updated privacy notice and terms" onCancel={(e) => e.preventDefault()}>
      <p>
        We updated the <a href="/privacy" target="_blank" rel="noopener">Privacy notice</a> and <a href="/terms" target="_blank" rel="noopener">Terms</a>.
        I am 18+ and agree to them.
      </p>
      {error && <p role="alert">{error}</p>}
      <button type="button" disabled={busy} onClick={onAccept}>{busy ? "Please wait…" : "I agree"}</button>
      <button type="button" data-variant="ghost" disabled={busy} onClick={() => void logout().then(() => router.replace("/login"))}>Sign out</button>
    </dialog>
  );
}

export function ConsentGate({ user }: { user: User | null }) {
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!user || user.consent_current !== false || done) return null;
  const accept = async () => {
    setBusy(true);
    setError(null);
    const r = await acceptConsent().catch(() => null);
    setBusy(false);
    if (r?.ok) setDone(true);
    else setError("Could not save your answer. Try again.");
  };
  return <ConsentDialog busy={busy} error={error} onAccept={() => void accept()} />;
}
