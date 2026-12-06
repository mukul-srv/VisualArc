"use client";

import Link from "next/link";
import styles from "@/components/auth.module.css";

export default function ErrorPage({ retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <div className="paper">
      <main className={`${styles.card} glass`}>
        <h1>Something went wrong</h1>
        <p role="alert">Try again, or go back to your projects.</p>
        <button type="button" data-variant="primary" onClick={() => retry()}>Try again</button>{" "}
        <Link href="/app">Back to projects</Link>
      </main>
    </div>
  );
}
