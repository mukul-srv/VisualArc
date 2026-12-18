import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// the app's "@/" alias, so a test can import a component that uses it
export default defineConfig({ resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } } });
