// The ratio row shared by the PDF scale panel and the drawing scale dialog.
export function RatioRow({ checked, value, onPick, onChange }: { checked: boolean; value: string; onPick: () => void; onChange: (v: string) => void }) {
  return (
    <>
      <label><input type="radio" checked={checked} onChange={onPick} /> Ratio 1:</label>{" "}
      <input aria-label="Scale ratio N of 1:N" inputMode="decimal" size={6} value={value} onChange={(e) => onChange(e.target.value)} />
    </>
  );
}
