"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { dropNotice } from "../lib/upload-intake";
import Icon from "./Icon";
import styles from "./drop.module.css";

/** A drop target around a native file input. The input stays in the tab order and keeps its label and
 *  accept list; a dropped file goes to the same handler as a chosen one. `help` adds a "?" that lists
 *  the short format notes in place, with a link to the full /supported page. */
export default function DropZone({ label, accept, disabled, file, size, help, onFile }: { label?: string; accept: string; disabled?: boolean; file?: string; size?: number; help?: string[]; onFile: (file: File | undefined) => void }) {
  const [over, setOver] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  return (
    <>
      <div
        className={styles.zone}
        data-over={over || undefined}
        data-disabled={disabled || undefined}
        onDragOver={(e) => {
          e.preventDefault(); // otherwise the browser opens the file
          if (!disabled) setOver(true);
        }}
        onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (disabled) return;
          setNotice(dropNotice(e.dataTransfer.files));
          onFile(e.dataTransfer.files[0]);
        }}
      >
        <input type="file" aria-label={label} accept={accept} autoComplete="off" disabled={disabled} className={styles.input} onChange={(e) => { setNotice(null); onFile(e.target.files?.[0]); }} />
        <Icon name="upload" />
        {file ? <span className={styles.file}>{file}</span> : <span>Drop a file here, or choose one</span>}
        {file && size !== undefined && <small className={styles.file}>{size < 1024 ? `${size} B` : size < 1048576 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1048576).toFixed(1)} MB`}</small>}
      </div>
      {notice && <p role="status"><small>{notice}</small></p>}
      {help && <FormatHelp lines={help} />}
    </>
  );
}

function FormatHelp({ lines }: { lines: string[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div className={styles.help}>
      <button type="button" aria-label="Supported files" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>?</button>
      {open && (
        <div id={id} className={styles.helpList}>
          <ul>{lines.map((l) => <li key={l}>{l}</li>)}</ul>
          <Link href="/supported">All supported formats</Link>
        </div>
      )}
    </div>
  );
}

/** Shown in place after a .dwg is chosen. Dismissed for this file; a new file mounts it again (key by name). */
export function DwgNotice() {
  const [open, setOpen] = useState(true);
  if (!open) return null;
  return (
    <p role="status" className={styles.notice}>
      DXF reads best. We can convert DWG, but the conversion is not always reliable.{" "}
      <button type="button" onClick={() => setOpen(false)}>Dismiss</button>
    </p>
  );
}
