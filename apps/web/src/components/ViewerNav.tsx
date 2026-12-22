import Link from "next/link";
import type { CheckState } from "../lib/findings";
import { CheckMark } from "./CheckMark";

const LINK = { color: "var(--accent)" } as const;

// Notes over the viewer: the share-link label, the past-version banner and the unsaved-model hint. Navigation lives in the
// shell (tabs, explorer, menus). `shared` is null until the URL has been read: nothing account-related renders before that,
// so a share-link visitor never sees dashboard links (not even in the server render or the first client frame).
// `onSave`: inside the shell, saving happens in place; without it (standalone page) the dashboard is the only place.
export function ViewerNav({ shared, manifest, viewing, standalone, onSave, check }: { shared: boolean | null; manifest: { id: string; name: string } | null; viewing: number | null; standalone?: boolean; onSave?: () => void; check?: CheckState }) {
  if (shared === null) return null;
  if (!manifest)
    return shared || !standalone ? null : (
      <span role="note">
        {check && <CheckMark check={check} hint />}
        {onSave ? <button type="button" data-size="s" onClick={onSave}>Save as project</button> : <Link href="/app#unsaved" style={LINK}>Save as project</Link>}
      </span>
    );
  return (
    <div>
      {shared && <span>Shared view (read-only): {manifest.name}</span>}
      {viewing !== null && <b role="status"> Viewing version {viewing} (read-only)</b>}
      {check && <CheckMark check={check} mine={!shared} hint />}
    </div>
  );
}
