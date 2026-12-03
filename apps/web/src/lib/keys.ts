// User keyboard shortcuts: an override map (command id -> binding) merged into the registry. Pure.
import { COMMANDS, keyHint, type Command, type KeyLike } from "./commands";

export type Overrides = Record<string, string>;
export const keysKey = (userId: string) => `va.keys.${userId}`;

// The browser or the OS keeps these, or typing needs them.
const RESERVED = new Set(
  ["a", "c", "v", "x", "t", "n", "w", "q", "r", "l", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "-", "=", "shift+n", "shift+t", "shift+w", "shift+r", "shift+v", "shift+i", "shift+j", "shift+c"]
    .map((k) => `mod+${k}`)
    .concat("alt+d", "alt+e", "alt+f", "alt+f4"),
);
const TEXT_UNDO: Record<string, string> = { "mod+z": "edit.undo", "mod+shift+z": "edit.redo" };

/** The binding a keydown spells, or null while only modifiers are down. */
export function toBinding(e: KeyLike): string | null {
  if (["Control", "Meta", "Shift", "Alt", "AltGraph"].includes(e.key)) return null;
  const key = e.key.length === 1 ? e.key.toUpperCase() : e.key;
  return [(e.ctrlKey || e.metaKey) && "Mod", e.altKey && "Alt", e.shiftKey && "Shift", key].filter(Boolean).join("+");
}

const used = (c: Command) => [c.keybinding, ...(c.alsoKeys ?? [])].flatMap((k) => (k ? [k.toLowerCase()] : []));

export function applyOverrides(o: Overrides): Command[] {
  return COMMANDS.map((c) => (o[c.id] ? { ...c, keybinding: o[c.id], alsoKeys: undefined } : c));
}

/** Why `binding` cannot be given to the command `id`, in words; null when it can. */
export function bindingProblem(id: string, binding: string, o: Overrides): string | null {
  const parts = binding.split("+");
  const key = parts[parts.length - 1];
  const low = binding.toLowerCase();
  const shown = keyHint(binding);
  if (!parts.includes("Mod") && !parts.includes("Alt")) return `${shown} would get in the way of typing: add ${keyHint("Mod")} or Alt.`;
  // arrows, Enter, Tab, Escape and the rest belong to the shell, menus and text fields
  if (!/^(\S|F([1-9]|1[0-2]))$/.test(key)) return `${shown} is used for moving around (tabs, menus, text). Pick a letter, digit, symbol or F key.`;
  if (RESERVED.has(low) || (TEXT_UNDO[low] && TEXT_UNDO[low] !== id)) return `${shown} is reserved by the browser or for editing text.`;
  const other = applyOverrides(o).find((c) => c.id !== id && used(c).includes(low));
  return other ? `${shown} is already used by "${other.title}".` : null;
}

/** Only overrides that name a known command and are still allowed; anything else in storage is ignored. */
export function cleanOverrides(raw: unknown): Overrides {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const out = Object.fromEntries(Object.entries(raw).filter(([id, b]) => typeof b === "string" && COMMANDS.some((c) => c.id === id))) as Overrides;
  for (;;) {
    const bad = Object.keys(out).find((id) => bindingProblem(id, out[id], out));
    if (!bad) return out;
    delete out[bad];
  }
}

/** The change from `before` to `next`, made on top of `stored` (another browser tab may have changed other commands). */
export function mergeOverrides(stored: Overrides, before: Overrides, next: Overrides): Overrides {
  if (!Object.keys(next).length) return {}; // reset all
  const out = { ...stored };
  for (const id of new Set([...Object.keys(before), ...Object.keys(next)])) {
    if (before[id] === next[id]) continue;
    if (next[id]) out[id] = next[id];
    else delete out[id];
  }
  return cleanOverrides(out);
}

/** Back to the default; refused when another command has taken that default meanwhile. */
export function resetBinding(id: string, o: Overrides): { overrides: Overrides; problem: string | null } {
  const next = { ...o };
  delete next[id];
  const clash = used(COMMANDS.find((c) => c.id === id)!);
  const other = applyOverrides(next).find((c) => c.id !== id && used(c).some((k) => clash.includes(k)));
  return other ? { overrides: o, problem: `The default is now used by "${other.title}". Reset or change that one first.` } : { overrides: next, problem: null };
}
