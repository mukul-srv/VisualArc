import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import { Suspense, type ReactNode } from "react";
import { Gloock, IBM_Plex_Mono, Schibsted_Grotesk } from "next/font/google";
import PlanLoader from "@/components/PlanLoader";
import Effects from "@/components/Effects";
import { THEME_COLORS, themeInitScript } from "@/lib/theme";
import { SITE_URL } from "@/lib/origin";
import Sprite from "@/components/Sprite";
import "@/styles/tokens.css";
import "@/styles/glass.css";
import "@/styles/controls.css";
import "@/styles/motion.css";
import "./globals.css";

// OFL 1.1 (public/licences); fetched at build and served from our origin.
// the html look classes below key the landing stylesheet; app styles ignore them
const gloock = Gloock({ variable: "--font-gloock", weight: "400", subsets: ["latin"], display: "swap" });
const schibsted = Schibsted_Grotesk({ variable: "--font-schibsted", subsets: ["latin"], display: "swap" });
const plexMono = IBM_Plex_Mono({ variable: "--font-plex-mono", weight: ["400", "500"], subsets: ["latin"], display: "swap" });

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "Edifeye", template: "%s | Edifeye" },
  description: "Floor plans to 3D building models in the browser.",
  openGraph: { siteName: "Edifeye", type: "website", title: "Edifeye", description: "Floor plans to 3D building models in the browser." },
  twitter: { card: "summary_large_image" },
};

export const viewport: Viewport = { themeColor: [{ media: "(prefers-color-scheme: light)", color: THEME_COLORS.light }, { media: "(prefers-color-scheme: dark)", color: THEME_COLORS.dark }] };

export default function RootLayout({ children }: LayoutProps<"/">) {
  // The script nonce is per request: this boundary above <html> renders every page at request time.
  return (
    <Suspense>
      <Document>{children}</Document>
    </Suspense>
  );
}

async function Document({ children }: { children: ReactNode }) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <html lang="en" className={`${gloock.variable} ${schibsted.variable} ${plexMono.variable} type-b theme-graphite cards-glass btn-5`} suppressHydrationWarning>
      <head><script nonce={nonce} suppressHydrationWarning dangerouslySetInnerHTML={{ __html: themeInitScript }} /></head>
      <body>
        <Sprite />
        {children}
        <div className="boot"><PlanLoader /></div>
        <Effects />
      </body>
    </html>
  );
}
