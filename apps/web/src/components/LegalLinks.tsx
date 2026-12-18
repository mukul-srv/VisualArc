import styles from "./LegalLinks.module.css";

/** The Privacy and Terms links shown under the sign-in card and in the app's status bar.
 *  `newTab` keeps a half-filled form or an open workspace where it is. */
export function LegalLinks({ newTab, className }: { newTab?: boolean; className?: string }) {
  const tab = newTab ? { target: "_blank", rel: "noopener" } : {};
  return (
    <span className={className}>
      <a href="/privacy" className={styles.link} {...tab}>Privacy notice</a> · <a href="/terms" className={styles.link} {...tab}>Terms</a>
    </span>
  );
}
