import { mkdirSync } from "node:fs";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

mkdirSync("e2e-results", { recursive: true });
// One id per run, inherited by the workers: setup registers owner-<id>@e2e.test and viewer-<id>@e2e.test.
process.env.E2E_RUN ??= Date.now().toString(36);
const ci = !!process.env.CI;
// API runs against a scratch DB (DATABASE_URL from the environment, never `visual_arc`); output goes to a file, not the agent's context.
const dbUrl = process.env.DATABASE_URL;
if (!dbUrl || /\/visual_arc(\?|$)/.test(dbUrl))
  throw new Error("e2e writes to Postgres: set DATABASE_URL to a scratch database (not `visual_arc`), e.g. postgresql+psycopg://visual_arc:visual_arc@localhost:5432/visual_arc_agent");
// CI has no Blender: a stub writes the bake outputs. E2E_BAKE_BLENDER runs a real one instead.
const bakeBlender = process.env.E2E_BAKE_BLENDER ?? path.resolve(__dirname, "e2e", process.platform === "win32" ? "stub-bake.cmd" : "stub-bake.py");
// The API gets 127.0.0.1 for "localhost": the name tries ::1 first, and Docker's IPv6 port hangs ~60 s per connection on Windows.
const api = "uv run uvicorn api.main:app --port 8000 > ../../apps/web/e2e-results/api.log 2>&1";

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000, // upload flows (generate, save, cold dev-server route compiles) exceed the 30s default
  outputDir: "e2e-results/artifacts",
  reporter: [["line"], ["json", { outputFile: "e2e-results/results.json" }]],
  retries: ci ? 1 : 0,
  workers: ci ? 1 : 2,
  expect: { timeout: 10_000 }, // a page that waits on an API load needs more than 5 s on a cold server
  use: { baseURL: "http://localhost:3000", trace: "on-first-retry", screenshot: "only-on-failure" },
  projects: [
    { name: "setup", testMatch: /.*\.setup\.ts/ },
    {
      name: "chromium",
      dependencies: ["setup"],
      testMatch: /.*\.e2e\.ts/,
      use: { ...devices["Desktop Chrome"], storageState: "e2e/.auth/owner.json" },
    },
  ],
  webServer: [
    {
      command: api,
      cwd: "../../services/api",
      env: { DATABASE_URL: dbUrl.replace("@localhost", "@127.0.0.1"), BAKE_BLENDER: bakeBlender, AUTH_RATE_LIMIT_PER_MIN: "200", UPLOAD_RATE_LIMIT_PER_MIN: "1000", MAX_USER_JOBS: "50", MUTATION_RATE_LIMIT_PER_MIN: "1000", MAX_USER_UPLOADS: "1000", MAX_PROJECT_VERSIONS: "1000", API_SKIP_DOTENV: "1", REQUIRE_EMAIL_VERIFICATION: "0" },
      url: "http://127.0.0.1:8000/health",
      reuseExistingServer: false, // a reused API could carry the dev .env and DB
      timeout: 120_000,
    },
    { command: ci ? "npm run start" : "npm run dev", url: "http://localhost:3000", reuseExistingServer: !ci, stdout: "ignore", timeout: 120_000 },
  ],
});
