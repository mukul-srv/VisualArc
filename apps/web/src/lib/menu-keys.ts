/** Menu-bar roving: Left/Right wrap, Home/End jump; null for other keys. */
export function menuTarget(i: number, n: number, key: string): number | null {
  if (n <= 0) return null;
  if (key === "ArrowRight") return (i + 1) % n;
  if (key === "ArrowLeft") return (i + n - 1) % n;
  if (key === "Home") return 0;
  if (key === "End") return n - 1;
  return null;
}
