/** The page policy (src/proxy.ts). Everything is same-origin except what the viewer needs: blob:/data: images and fetches (GLB textures, Draco), inline styles (React style props). */
export function contentSecurityPolicy(nonce: string, dev: boolean): string {
  return [
    "default-src 'self'",
    // wasm-unsafe-eval: the Draco decoder (furniture and sample models); unsafe-eval: React's dev build only
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' 'wasm-unsafe-eval'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'", // style props and Next's injected <style>; no script runs from CSS
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src 'self' blob: data:${dev ? " ws: wss:" : ""}`, // GLTFLoader fetches blob:/data: URLs; dev: HMR socket
    "worker-src 'self' blob:", // DRACOLoader runs its decoder in a blob: worker
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}
