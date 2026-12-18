import type { ReactNode } from "react";
import { CONTACT_EMAIL, NOTICE_VERSION } from "@/lib/legal";
import styles from "@/app/supported/supported.module.css";
import Wordmark from "@/components/Wordmark";

export function Contact() {
  return CONTACT_EMAIL ? <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a> : <span>(the operator of this site has not set a contact address yet)</span>;
}

/** The frame of the public Privacy and Terms pages: no account, no API. */
export function LegalPage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className={`${styles.page} paper`}>
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- full load keeps the landing stylesheet off app pages */}
      <p><a href="/" aria-label="Edifeye home"><Wordmark /></a></p>
      <h1>{title}</h1>
      {children}
      <p className={styles.measured}>Version {NOTICE_VERSION}</p>
    </main>
  );
}
