/** Whether the loop must draw: input or a change within the last `grace` ms, or anything that animates. */
export function needsFrame(s: { now: number; lastInput: number; walking: boolean; rendering: boolean; doorsMoving: boolean }, grace = 2000): boolean {
  return s.now - s.lastInput <= grace || s.walking || s.rendering || s.doorsMoving;
}
