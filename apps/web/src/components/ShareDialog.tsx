"use client";

import { useEffect, useRef } from "react";
import { leaveDialog } from "../lib/leave-dialog";
import { ShareLink } from "./ShareLink";

/** Share from a menu command (File > Share…), where there is no button to anchor to. It is the same body as the
 *  viewer's Share popover; Esc or a click outside closes it. Mount only while open. */
export function ShareDialog({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    d?.showModal();
    d?.focus();
    return () => {
      d?.close();
      leaveDialog(d);
      opener?.focus?.();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label="Share"
      tabIndex={-1}
      className="share-dialog"
      onClose={() => !ref.current?.open && onClose()}
      onClick={(e) => e.target === ref.current && onClose()} // the backdrop is part of the dialog box
    >
      <ShareLink projectId={projectId} />
    </dialog>
  );
}
