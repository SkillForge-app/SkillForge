import type { Metadata } from "next";
import "./globals.css";
import CookieConsent from "@/components/cookie-consent";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "https://skillforge.app"),
  title: {
    default: "SkillForge — ابنِ مهاراتك الذكية",
    template: "%s | SkillForge",
  },
  description: "حوّل أفكارك إلى مهارات ذكية، خطوة بخطوة.",
  applicationName: "SkillForge",
  alternates: {
    canonical: "/",
  },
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
  robots: {
    index: true,
    follow: true,
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ar" dir="rtl">
      <body>
        {children}
        <CookieConsent />
      </body>
    </html>
  );
}

