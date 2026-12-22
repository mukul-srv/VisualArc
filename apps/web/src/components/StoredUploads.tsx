"use client";

import { useEffect, useState } from "react";
import { deleteUpload, listUploads, type StoredUpload } from "../lib/uploads";
import { ConfirmDialog } from "./ConfirmDialog";
import { Hint } from "./Hint";

/** Unused uploads, each with a Delete to free a slot of the account cap. Renders nothing when there are none. */
export function StoredUploads() {
  const [items, setItems] = useState<StoredUpload[]>([]);
  const [asking, setAsking] = useState<StoredUpload | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void listUploads().then((r) => r.ok && setItems(r.uploads));
  }, []);

  async function remove(u: StoredUpload) {
    setBusy(true);
    const err = await deleteUpload(u.id);
    setBusy(false);
    setError(err);
    if (err) return;
    setItems((o) => o.filter((x) => x.id !== u.id));
    setAsking(null);
  }

  if (!items.length) return null;
  return (
    <section>
      <h2>
        Stored uploads <Hint text="Files you uploaded but have not built a model from. Deleting one frees a slot of your upload limit." />
      </h2>
      <ul>
        {items.map((u) => (
          <li key={u.id}>
            {u.filename ?? "Untitled upload"}{" "}
            <button type="button" onClick={() => { setError(null); setAsking(u); }}>Delete</button>
          </li>
        ))}
      </ul>
      {error && !asking && <p role="alert">{error}</p>}
      {asking && (
        <ConfirmDialog label="Delete upload" confirmLabel="Delete" busy={busy} onConfirm={() => remove(asking)} onCancel={() => setAsking(null)}>
          Delete {asking.filename ?? "this upload"} for good?
          {error && <p role="alert">{error}</p>}
        </ConfirmDialog>
      )}
    </section>
  );
}
