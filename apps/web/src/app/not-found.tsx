import Link from "next/link";
import styles from "@/components/auth.module.css";

export default function NotFound() {
  return (
    <div className="paper">
      <main className={`${styles.card} glass`}>
        <h1>Page not found</h1>
        <p>This page does not exist or you do not have access.</p>
        <p>
          <Link href="/app">Back to projects</Link>
        </p>
      </main>
    </div>
  );
}
