import type { Metadata } from "next";
import "./globals.css";
import CookieConsent from "@/components/cookie-consent";
import ThemeScript from "@/components/theme-script";
import { rootRobots, siteUrl } from "@/lib/site";

const baseUrl = siteUrl();

// P0-8 (F-11): no fallback domain (a production build fails without NEXT_PUBLIC_SITE_URL), no
// canonical here (each page sets its own; a root canonical would point every page at "/"), and
// noindex unless the build is NEXT_PUBLIC_INDEXABLE=true.
export const metadata: Metadata = {
  ...(baseUrl ? { metadataBase: new URL(baseUrl) } : {}),
  title: {
    default: "SkillForge — ابنِ مهاراتك الذكية",
    template: "%s | SkillForge",
  },
  description: "حوّل أفكارك إلى مهارات ذكية، خطوة بخطوة.",
  applicationName: "SkillForge",
  openGraph: {
    type: "website",
    locale: "ar_EG",
    siteName: "SkillForge",
    title: "SkillForge — ابنِ مهاراتك الذكية",
    description: "حوّل أفكارك إلى مهارات ذكية، خطوة بخطوة.",
  },
  twitter: {
    card: "summary",
    title: "SkillForge — ابنِ مهاراتك الذكية",
    description: "حوّل أفكارك إلى مهارات ذكية، خطوة بخطوة.",
  },
  robots: rootRobots(),
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning: the theme script changes <html> before React hydrates it.
    <html lang="ar" dir="rtl" suppressHydrationWarning>
      <head>
        <ThemeScript />
      </head>
      <body>
        {children}
        <CookieConsent />
      </body>
    </html>
  );
}
