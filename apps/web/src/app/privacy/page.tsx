import type { Metadata } from "next";
import { Contact, LegalPage } from "@/components/LegalPage";

export const metadata: Metadata = { title: "Privacy notice" };

// Every statement here describes what the code stores and does; change it with the code, and bump NOTICE_VERSION.
export default function PrivacyPage() {
  return (
    <LegalPage title="Privacy notice">
      <p>This notice is for India&apos;s Digital Personal Data Protection Act (DPDP) and the EU and UK GDPR. Questions, requests and complaints go to <Contact />.</p>

      <h2>What is stored</h2>
      <ul>
        <li>Account: email address, display name, a hash of your password (never the password), and when you accepted this notice and which version, and whether you want notification emails.</li>
        <li>Google or GitHub sign-in, if you use it: your account identifier there, and the email and name it shares.</li>
        <li>Sign-in: a hash of each session token and its expiry, and a hash of a pending email code.</li>
        <li>Your work: uploaded drawings, pictures and file names, the models and projects built from them, their settings and history, comments, and the email addresses of people you share with or invite.</li>
        <li>Server logs: network (IP) address, requested addresses and errors.</li>
      </ul>

      <h2>Why</h2>
      <p>To run your account and turn your plans into 3D models (your consent, and the service you asked for), and to keep the service secure and working (legitimate interest). Notification emails (new comments, long jobs that finished) can be switched off in your profile. There is no advertising, no analytics and no sale of data.</p>

      <h2>Cookies and browser storage</h2>
      <p>Only essential cookies: one keeps you signed in (up to 30 days), and one lasts 10 minutes while you sign in with Google or GitHub. Your browser also keeps your preferences, such as theme, layout, shortcuts and starred projects. Nothing tracks you, so there is no cookie banner.</p>

      <h2>Who receives it</h2>
      <ul>
        <li>Google or GitHub, only if you choose to sign in with them.</li>
        <li>The email (SMTP) provider that delivers your codes, invitations and notifications.</li>
        <li>The hosting provider that runs the server.</li>
        <li>People you share a project with, and anyone holding a share link you create.</li>
      </ul>

      <h2>How long</h2>
      <p>Account data and your work are kept until you delete your account. Deleting a single project or model hides it, but its files stay until you delete your account. An email code stops working after 10 minutes and a sign-in after 30 days.</p>

      <h2>Your rights</h2>
      <ul>
        <li>Access: Profile, then Download my data.</li>
        <li>Correction: change your name or password on your Profile. For anything else, write to us.</li>
        <li>Erasure and withdrawing consent: Profile, then Delete account. This removes your account, projects, uploads, models, comments, sign-ins and share links. Drawings and floors you added to another person&apos;s project stay with that project, and server logs are not changed.</li>
        <li>Objection or restriction of processing: write to us.</li>
        <li>Nomination: you may name a person to use these rights if you die or cannot act. Write to us.</li>
        <li>Grievance: write to <Contact />. If the answer does not resolve it, you may complain to the Data Protection Board of India or your data protection authority.</li>
      </ul>

      <h2>Data breaches</h2>
      <p>If a breach of personal data affects you, we will tell you and the authorities as the law requires.</p>

      <h2>Children</h2>
      <p>Edifeye is only for people aged 18 or over.</p>
    </LegalPage>
  );
}
