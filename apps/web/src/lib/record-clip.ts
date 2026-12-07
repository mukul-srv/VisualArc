// Records a canvas to a video file in the browser: no upload, no server. Pure apart from the browser APIs it is given.
export type Clip = { blob: Blob; mime: string; ext: "mp4" | "webm" };
export type RecordOptions = { ms?: number; fps?: number; signal?: AbortSignal };

export const MAX_MS = 20_000;
const TYPES = ["video/mp4;codecs=avc1", "video/webm;codecs=vp9", "video/webm"] as const;

/** The best container this browser can record, or null. */
export function pickMime(rec: Pick<typeof MediaRecorder, "isTypeSupported"> | undefined = globalThis.MediaRecorder): string | null {
  return TYPES.find((t) => rec?.isTypeSupported?.(t)) ?? null;
}

/** Records `canvas` for `ms` (at most 20 s) and resolves with the video; an aborted `signal` ends the clip early but keeps what was recorded. */
export function recordCanvas(canvas: HTMLCanvasElement, { ms = MAX_MS, fps = 30, signal }: RecordOptions = {}): Promise<Clip> {
  if (typeof MediaRecorder === "undefined" || typeof canvas.captureStream !== "function") {
    return Promise.reject(new Error("Recording is not supported in this browser."));
  }
  const mime = pickMime();
  if (!mime) return Promise.reject(new Error("This browser cannot record video (no supported format)."));
  return new Promise((resolve, reject) => {
    const stream = canvas.captureStream(fps);
    const rec = new MediaRecorder(stream, { mimeType: mime });
    const parts: Blob[] = [];
    // a canvas that has not changed sends no frame: ask for one at both ends so a still view still records
    const frame = () => (stream.getVideoTracks?.()[0] as CanvasCaptureMediaStreamTrack | undefined)?.requestFrame?.();
    // stop once the first chunk exists (an instant stop would give an empty file); give up waiting after 3 s
    let stopping = false, fallback: ReturnType<typeof setTimeout> | undefined;
    const stop = () => {
      if (rec.state === "inactive" || stopping) return;
      stopping = true;
      frame();
      if (parts.length) return rec.stop();
      rec.requestData();
      fallback = setTimeout(() => rec.state !== "inactive" && rec.stop(), 3000);
    };
    const timer = setTimeout(stop, Math.min(Math.max(ms, 0), MAX_MS));
    const done = () => { clearTimeout(timer); clearTimeout(fallback); signal?.removeEventListener("abort", stop); stream.getTracks().forEach((t) => t.stop()); };
    rec.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); if (stopping && parts.length && rec.state !== "inactive") rec.stop(); };
    rec.onerror = () => { done(); reject(new Error("Recording failed.")); };
    rec.onstop = () => {
      done();
      if (!parts.length) return reject(new Error("Nothing was recorded."));
      resolve({ blob: new Blob(parts, { type: mime }), mime, ext: mime.startsWith("video/mp4") ? "mp4" : "webm" });
    };
    rec.start(250);
    frame();
    if (signal?.aborted) stop();
    else signal?.addEventListener("abort", stop, { once: true });
  });
}

/** Saves a clip as `<name>-walkthrough.<ext>`. */
export function downloadClip(clip: Clip, name: string) {
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(clip.blob), download: `${name.replace(/[^\w-]+/g, "-") || "model"}-walkthrough.${clip.ext}` });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
