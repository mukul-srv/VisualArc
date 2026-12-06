import styles from "./plan-loader.module.css";

// A tiny floor plan that draws itself on a loop: the app's own pen-trace motion, used wherever a page waits.
const WALLS = ["M8 14H56V50H8Z", "M30 14V32", "M30 32H56"];

export default function PlanLoader({ label = "Loading" }: { label?: string }) {
  return (
    <div className={styles.wrap} role="status" aria-live="polite">
      <svg className={styles.plan} viewBox="0 0 64 64" aria-hidden="true">
        {WALLS.map((d, i) => (
          <path key={d} d={d} pathLength={1} style={{ animationDelay: `${i * 0.25}s` }} />
        ))}
        <circle cx="44" cy="41" r="2.4" className={styles.dot} />
      </svg>
      <span className={styles.label}>{label}</span>
    </div>
  );
}
