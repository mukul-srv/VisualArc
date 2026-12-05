"use client";

import { useState } from "react";
import Icon from "./Icon";
import styles from "./drop.module.css";

/** A drop target around a native file input. The input stays in the tab order and keeps its label and
 *  accept list; a dropped file goes to the same handler as a chosen one. */
export default function DropZone({ label, accept, disabled, file, size, onFile }: { label?: string; accept: string; disabled?: boolean; file?: string; size?: number; onFile: (file: File | undefined) => void }) {
  const [over, setOver] = useState(false);
  return (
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
        if (!disabled) onFile(e.dataTransfer.files[0]);
      }}
    >
      <input type="file" aria-label={label} accept={accept} autoComplete="off" disabled={disabled} className={styles.input} onChange={(e) => onFile(e.target.files?.[0])} />
      <Icon name="upload" />
      {file ? <span className={styles.file}>{file}</span> : <span>Drop a file here, or choose one</span>}
      {file && size !== undefined && <small className={styles.file}>{size < 1024 ? `${size} B` : size < 1048576 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1048576).toFixed(1)} MB`}</small>}
    </div>
  );
}
