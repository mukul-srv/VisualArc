// Looks of the surroundings per staged style (the same three as lib/finishes.ts STYLES) and per UI theme.
// Pure data: surroundings.ts tints the library sets with these, so one style reads as one palette:
// warm = brick wall and pavers, light = white render and pavers, dark = dark stone and gravel.
import type { StyleId } from "./finishes";

export type SiteStyle = { wall: "brick" | "stone" | "plaster"; wallTint: string; cap: string; capSet: "concrete" | "stone"; path: "pavers" | "gravel"; pathTint: string; lawn: string };

export const SITE_STYLE: Record<StyleId, SiteStyle> = {
  warm: { wall: "brick", wallTint: "#f0dccb", cap: "#d9d2c4", capSet: "concrete", path: "pavers", pathTint: "#efe6d6", lawn: "#e4e6c8" },
  light: { wall: "plaster", wallTint: "#f6f2ea", cap: "#e6e2d8", capSet: "concrete", path: "pavers", pathTint: "#ffffff", lawn: "#e6ebd8" },
  dark: { wall: "stone", wallTint: "#b4aea6", cap: "#9a948b", capSet: "stone", path: "gravel", pathTint: "#c9c3b8", lawn: "#d2d9c4" },
};

/** Multiplied into every surface in the dark UI theme (evening light): cool and dim. */
export const TONE = { light: "#ffffff", dark: "#7384a2" };

/** Sky, haze and distant trees per UI theme. */
export const SKY = {
  light: { top: "#cddbe8", horizon: "#eef1ee", far: "#a9bba0" },
  dark: { top: "#12151b", horizon: "#2a2f36", far: "#222c2a" },
};
