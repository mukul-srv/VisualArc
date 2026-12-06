import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // vanilla scene scripts ported as-is from the approved demo
    "src/landing/**/*.js",
    // third-party Draco decoder, shipped unmodified
    "public/landing/draco/**",
  ]),
]);

export default eslintConfig;
