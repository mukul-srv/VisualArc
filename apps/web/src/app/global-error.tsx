"use client";

// Replaces the root layout when it fails, so it brings its own <html>, and no app styles.
export default function GlobalError({ reset, unstable_retry }: { error: Error & { digest?: string }; reset?: () => void; unstable_retry?: () => void }) {
  const again = unstable_retry ?? reset ?? (() => location.reload());
  return (
    <html lang="en">
      <body style={{ margin: 0, minHeight: "100vh", display: "grid", placeContent: "center", gap: 12, textAlign: "center", fontFamily: "system-ui, sans-serif", background: "#F2F1EE", color: "#17181A" }}>
        <h1 style={{ fontWeight: 500 }}>Something went wrong</h1>
        <p role="alert">Try again, or head home.</p>
        <p>
          <button type="button" onClick={() => again()}>Try again</button>{" "}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/">Home</a>
        </p>
      </body>
    </html>
  );
}
