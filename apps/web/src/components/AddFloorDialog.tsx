"use client";

import { useEffect, useRef } from "react";
import { leaveDialog } from "../lib/leave-dialog";
import { UploadFlow } from "./UploadFlow";

/** Add a floor where the person already is: the upload flow in a dialog on the project page; closing returns to the Floors list. */
export function AddFloorDialog({ projectId, onAdded, onClose }: { projectId: string; onAdded: (floorId?: string) => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    d?.showModal();
    return () => {
      d?.close();
      leaveDialog(d);
    };
  }, []);
  return (
    <dialog ref={ref} aria-label="Add floor" style={{ width: "min(880px, calc(100vw - 24px))" }} onClose={() => !ref.current?.open && onClose()}>
      <UploadFlow shell={{ project: projectId, openModel: (m) => onAdded("floor" in m ? m.floor : undefined) }} />
      <p><button type="button" data-variant="ghost" onClick={() => ref.current?.close()}>Close</button></p>
    </dialog>
  );
}
