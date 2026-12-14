/** The page policy (src/proxy.ts). Only scripts, workers, plugins, base and framing are restricted. */
export function contentSecurityPolicy(nonce: string, dev: boolean): string {
  return [
    // wasm-unsafe-eval: the Draco decoder (furniture and sample models); unsafe-eval: React's dev build only
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' 'wasm-unsafe-eval'${dev ? " 'unsafe-eval'" : ""}`,
    "worker-src 'self' blob:", // DRACOLoader runs its decoder in a blob: worker
    "object-src 'none'",
    "base-uri 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}
