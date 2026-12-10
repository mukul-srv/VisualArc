// Lists the issue codes the API can raise (code="..." in services/api/src). Run from apps/web:
//   node scripts/server-codes.mjs > src/lib/server-issue-codes.json
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../services/api/src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const codes = new Set();
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p);
    else if (name.endsWith(".py")) for (const m of readFileSync(p, "utf8").matchAll(/(?:code=|"code": |\bissue\(|\.append\(\()"([a-z0-9_]+)"/g)) codes.add(m[1]);
  }
};
walk(root);
console.log(JSON.stringify([...codes].sort(), null, 2));
