import Link from "next/link";

const LINK = { color: "var(--accent)" } as const;

// Notes over the viewer: the share-link label, the past-version banner and the unsaved-model hint. Navigation lives in the
// shell (tabs, explorer, menus). `shared` is null until the URL has been read: nothing account-related renders before that,
// so a share-link visitor never sees dashboard links (not even in the server render or the first client frame).
export function ViewerNav({ shared, manifest, viewing, standalone }: { shared: boolean | null; manifest: { id: string; name: string } | null; viewing: number | null; standalone?: boolean }) {
  if (shared === null) return null;
  if (!manifest)
    return shared || !standalone ? null : (
      <p role="note">
        This model is not saved to a project yet. <Link href="/app#unsaved" style={LINK}>Save as project</Link> on the dashboard to keep versions and share it.
      </p>
    );
  return (
    <div>
      {shared && <span>Shared view (read-only): {manifest.name}</span>}
      {viewing !== null && <b role="status"> Viewing version {viewing} (read-only)</b>}
    </div>
  );
}
