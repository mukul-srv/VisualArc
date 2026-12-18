"use client";

import styles from "@/components/auth.module.css";

type Props = { error: Error & { digest?: string }; reset?: () => void; unstable_retry?: () => void };

// Next passes `reset` (older) or `unstable_retry` (16.2+); a full reload is the fallback.
export default function ErrorPage({ reset, unstable_retry }: Props) {
  const again = unstable_retry ?? reset ?? (() => location.reload());
  return (
    <div className="paper">
      <main className={`${styles.card} glass`}>
        <h1>Something went wrong</h1>
        <p role="alert">Try again, or head home.</p>
        <button type="button" data-variant="primary" onClick={() => again()}>Try again</button>{" "}
        {/* a full load: the landing page is a separate document */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a href="/">Home</a>
      </main>
    </div>
  );
}
