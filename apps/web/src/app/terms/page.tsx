import type { Metadata } from "next";
import { Contact, LegalPage } from "@/components/LegalPage";

export const metadata: Metadata = { title: "Terms" };

export default function TermsPage() {
  return (
    <LegalPage title="Terms">
      <p>Edifeye is a portfolio project that turns floor plans into 3D models. By creating an account you accept these terms and the <a href="/privacy">Privacy notice</a>.</p>

      <h2>Your account</h2>
      <p>You must be 18 or over. Keep your sign-in details to yourself. You can delete your account at any time from your Profile.</p>

      <h2>Your drawings</h2>
      <p>They stay yours. You allow Edifeye to store and process them only to provide the service to you and the people you share with. Upload only drawings you have the right to use.</p>

      <h2>Fair use</h2>
      <p>Do not break the law, try to reach other people&apos;s data, or overload or attack the service. Accounts that do may be suspended or removed.</p>

      <h2>No warranty</h2>
      <p>Models can contain mistakes and assumed values. Do not use them for construction, engineering, safety or legal decisions without checking against the original drawings. The service is provided as is, may change or stop, and you should keep your own copies of your files. Liability is limited as far as the law allows; your legal rights are not affected.</p>

      <h2>Contact</h2>
      <p><Contact /></p>
    </LegalPage>
  );
}
