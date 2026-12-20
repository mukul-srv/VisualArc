import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ENGINE_LIMITS, LIMITS } from "./supported";

// Read the engine's Settings defaults from source, so the public copy cannot drift from the caps.
const SETTINGS = readFileSync(path.join(process.cwd(), "../../services/api/src/api/engine/settings.py"), "utf8");

function engineDefault(name: string): number {
  // nosemgrep: javascript.lang.security.audit.detect-non-literal-regexp.detect-non-literal-regexp -- name is a constant in this file
  const m = SETTINGS.match(new RegExp(`^\\s*${name}: int = ([\\d_]+)`, "m"));
  if (!m) throw new Error(`${name} not found in settings.py`);
  return Number(m[1].replaceAll("_", ""));
}

describe("supported limits", () => {
  it("mirror the engine Settings defaults", () => {
    expect(ENGINE_LIMITS.maxEntities).toBe(engineDefault("max_entities"));
    expect(ENGINE_LIMITS.maxWallSegments).toBe(engineDefault("max_wall_segments"));
    expect(ENGINE_LIMITS.maxIfcElements).toBe(engineDefault("max_ifc_elements"));
  });

  it("publish the engine caps, not the old 5000 figure", () => {
    expect(LIMITS[0]).toContain("20,000");
    expect(LIMITS[0]).toContain("600 wall lines");
    expect(LIMITS[0]).not.toContain("5000");
  });
});
