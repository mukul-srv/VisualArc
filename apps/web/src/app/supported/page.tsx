import type { Metadata } from "next";
import { FORMATS, LIMITS, MEASURED, READS_WELL } from "@/lib/supported";
import Wordmark from "@/components/Wordmark";
import styles from "./supported.module.css";

export const metadata: Metadata = { title: "Supported files" };

// Public, like the landing page: no account, no API. The copy lives in src/lib/supported.ts.
export default function SupportedPage() {
  const m = MEASURED;
  return (
    <main className={`${styles.page} paper`}>
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- full load keeps the landing stylesheet off app pages */}
      <p><a href="/" aria-label="Edifeye home"><Wordmark /></a></p>
      <h1>Supported files</h1>
      <section aria-labelledby="formats">
        <h2 id="formats">Formats</h2>
        <dl className={styles.formats}>
          {FORMATS.map((f) => (
            <div key={f.name}>
              <dt>{f.name}</dt>
              <dd>{f.note}</dd>
            </div>
          ))}
        </dl>
      </section>
      <section aria-labelledby="reads">
        <h2 id="reads">What reads well</h2>
        <ul>{READS_WELL.map((r) => <li key={r}>{r}</li>)}</ul>
      </section>
      <section aria-labelledby="limits">
        <h2 id="limits">Known limits</h2>
        <ul>{LIMITS.map((l) => <li key={l}>{l}</li>)}</ul>
      </section>
      <p className={styles.measured}>
        Measured on {m.files} sample drawings ({m.mix}): {m.full} read in full, {m.partial} with rooms missing, {m.notRead} not read. Pictures are not read automatically; you confirm each suggested wall.
      </p>
    </main>
  );
}
