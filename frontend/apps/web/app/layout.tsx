import type { Metadata } from "next";
import "./globals.css";
import RootDocument from "@/components/root-document";
import { openGraphLocale } from "@/lib/i18n/config";
import { getI18n, getLocale } from "@/lib/i18n/server";
import { rootRobots, siteUrl } from "@/lib/site";

// P0-8 (F-11): no fallback domain (a production build fails without NEXT_PUBLIC_SITE_URL), no
// canonical here (each page sets its own; a root canonical would point every page at "/"), and
// noindex unless the build is NEXT_PUBLIC_INDEXABLE=true.
export async function generateMetadata(): Promise<Metadata> {
  const baseUrl = siteUrl();
  const { locale, t } = await getI18n();
  const title = t("meta.title");
  const description = t("meta.description");
  return {
    ...(baseUrl ? { metadataBase: new URL(baseUrl) } : {}),
    title: { default: title, template: "%s | SkillForge" },
    description,
    applicationName: "SkillForge",
    openGraph: {
      type: "website",
      locale: openGraphLocale[locale],
      siteName: "SkillForge",
      title,
      description,
    },
    twitter: { card: "summary", title, description },
    robots: rootRobots(),
  };
}

// P0-i18n: the locale cookie is read here, so every page renders per request in its language.
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  return <RootDocument locale={await getLocale()}>{children}</RootDocument>;
}
