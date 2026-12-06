"use client";

import { useEffect, useState } from "react";
import Icon from "./Icon";

export default function CopyLink({ link }: { link: string }) {
  const [state, setState] = useState<"idle" | "copied" | "refused">("idle");
  useEffect(() => {
    if (state !== "copied") return;
    const t = setTimeout(() => setState("idle"), 2000);
    return () => clearTimeout(t);
  }, [state]);
  // clipboard is absent on insecure origins and can be refused: say so, the field stays selectable
  const copy = () => Promise.resolve().then(() => navigator.clipboard.writeText(link)).then(() => setState("copied"), () => setState("refused"));
  return (
    <>
      <button type="button" data-variant="secondary" onClick={copy}>
        {state === "copied" ? <Icon name="check" className="draw-check" /> : <Icon name="copy" />}
        Copy link
      </button>
      <span role="status">{state === "copied" ? "Copied" : state === "refused" ? <span className="error-text">Could not copy. Select the link and copy it.</span> : null}</span>
    </>
  );
}
