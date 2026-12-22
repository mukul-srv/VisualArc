// Lists the issue codes the API can raise (code="...", why = ("...", ...), SkeletonError(..., "..."), ternaries, in services/api/src).
// issues.test.ts calls serverCodes(); `node scripts/server-codes.mjs` prints the list.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../../services/api/src", import.meta.url));
export function serverCodes() {
const codes = new Set();
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p);
    else if (name.endsWith(".py")) {
      const src = readFileSync(p, "utf8");
      for (const m of src.matchAll(/(?:code=|"code": |\bissue\(|\.append\(\(|\bwhy = \(|SkeletonError\([^()\n]*, (?:code=)?)"([a-z0-9_]+)"/g)) codes.add(m[1]);
      // ternary: code = "a" if x else ("b" if y else "c")
      for (const t of src.matchAll(/\bcode = "[a-z0-9_]+" if [^\n]*else[^\n]*(?:\n[^\n]*"[a-z0-9_]+"\))?/g)) for (const m of t[0].matchAll(/"([a-z0-9_]+)"/g)) codes.add(m[1]);
    }
  }
};
walk(root);
return [...codes].sort((a, b) => a.localeCompare(b));
}

if (process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/").split("/").pop())) console.log(JSON.stringify(serverCodes(), null, 2));
