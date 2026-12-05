"use client";

import { useState } from "react";
import Icon from "./Icon";
import styles from "./drop.module.css";

/** A drop target around a native file input. The input stays in the tab order and keeps its label and
 *  accept list; a dropped file goes to the same handler as a chosen one. */
export default function DropZone({ label, accept, disabled, file, onFile }: { label?: string; accept: string; disabled?: boolean; file?: string; onFile: (file: File | undefined) => void }) {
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
      <span>{file ?? "Drop a file here, or choose one"}</span>
    </div>
  );
}
