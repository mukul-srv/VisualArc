import Link from "next/link";
import styles from "@/components/not-found.module.css";

// An empty blueprint: outer walls drawn, the rest never built. The dimension reads "?".
const SOLID = ["M60 60H420V260H230", "M170 260H60V60", "M230 260V200", "M170 260A60 60 0 0 1 230 200", "M60 36H420", "M60 30V42", "M420 30V42"];
const GHOST = ["M240 60V150", "M240 150H420", "M60 150H150"];

export default function NotFound() {
  return (
    <div className="paper">
      <main className={styles.page}>
        <svg className={styles.plan} viewBox="0 0 480 300" role="img" aria-label="An empty floor plan with a question mark where the rooms should be">
          {SOLID.map((d, i) => (
            <path key={d} d={d} pathLength={1} className={styles.solid} style={{ animationDelay: `${i * 0.18}s` }} />
          ))}
          {GHOST.map((d) => (
            <path key={d} d={d} className={styles.ghost} />
          ))}
          <text x="240" y="30" textAnchor="middle" className={styles.dim}>? m</text>
          <text x="330" y="222" textAnchor="middle" className={styles.q}>?</text>
          <circle cx="60" cy="60" r="4" className={styles.pen} />
        </svg>
        <p className={styles.sheet}>Sheet 404 · No plan on file</p>
        <h1>Oops, wrong address.</h1>
        <p>There is no building here. The page may have moved, or you may not have access to it.</p>
        <p className={styles.actions}>
          <Link href="/app" data-button data-variant="primary">Back to projects</Link>
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- the landing page is a separate document: load it whole */}
          <a href="/" data-button>Home</a>
        </p>
      </main>
    </div>
  );
}
