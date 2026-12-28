import type { Metadata } from "next";
import "./globals.css";
import CookieConsent from "@/components/cookie-consent";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "https://skillforge.app"),
  title: {
    default: "SkillForge â€” Ø§Ø¨Ù†Ù Ù…Ù‡Ø§Ø±Ø§ØªÙƒ Ø§Ù„Ø°ÙƒÙŠØ©",
    template: "%s | SkillForge",
  },
  description: "Ø­ÙˆÙ‘Ù„ Ø£ÙÙƒØ§Ø±Ùƒ Ø¥Ù„Ù‰ Ù…Ù‡Ø§Ø±Ø§Øª Ø°ÙƒÙŠØ©ØŒ Ø®Ø·ÙˆØ© Ø¨Ø®Ø·ÙˆØ©.",
  applicationName: "SkillForge",
  alternates: {
    canonical: "/",
  },
  openGraph: {
    type: "website",
    locale: "ar_EG",
    siteName: "SkillForge",
    title: "SkillForge â€” Ø§Ø¨Ù†Ù Ù…Ù‡Ø§Ø±Ø§ØªÙƒ Ø§Ù„Ø°ÙƒÙŠØ©",
    description: "Ø­ÙˆÙ‘Ù„ Ø£ÙÙƒØ§Ø±Ùƒ Ø¥Ù„Ù‰ Ù…Ù‡Ø§Ø±Ø§Øª Ø°ÙƒÙŠØ©ØŒ Ø®Ø·ÙˆØ© Ø¨Ø®Ø·ÙˆØ©.",
  },
  twitter: {
    card: "summary",
    title: "SkillForge â€” Ø§Ø¨Ù†Ù Ù…Ù‡Ø§Ø±Ø§ØªÙƒ Ø§Ù„Ø°ÙƒÙŠØ©",
    description: "Ø­ÙˆÙ‘Ù„ Ø£ÙÙƒØ§Ø±Ùƒ Ø¥Ù„Ù‰ Ù…Ù‡Ø§Ø±Ø§Øª Ø°ÙƒÙŠØ©ØŒ Ø®Ø·ÙˆØ© Ø¨Ø®Ø·ÙˆØ©.",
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

