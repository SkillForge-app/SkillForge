import type { Metadata } from "next";
import LegalPage from "@/components/legal-page";
import { CookiePreferencesButton } from "@/components/cookie-consent";
import { getI18n } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getI18n();
  return {
    title: t("privacy.metaTitle"),
    description: t("privacy.metaDescription"),
    alternates: { canonical: "/privacy" },
  };
}

export default async function PrivacyPage() {
  const { t } = await getI18n();
  // The column name stays left-to-right inside the sentence, in both languages.
  const [aiBefore, aiAfter] = t("privacy.aiBody").split("{field}");
  return (
    <LegalPage title={t("privacy.title")} eyebrow={t("privacy.eyebrow")}>
      <p>
        <strong>{t("privacy.draftNotice")}</strong> {t("privacy.draftDetails")}
      </p>

      <h2>{t("privacy.aiHeading")}</h2>
      <p>
        {aiBefore}
        <span dir="ltr">design_runs.request_text</span>
        {aiAfter}
      </p>
      <p>{t("privacy.aiLogs")}</p>

      <h2>{t("privacy.analyticsHeading")}</h2>
      <p>{t("privacy.analyticsBody")}</p>

      <h2>{t("privacy.hostingHeading")}</h2>
      <p>{t("privacy.hostingBody")}</p>

      <h2>{t("privacy.sourcesHeading")}</h2>
      <p>{t("privacy.sourcesBody")}</p>
      <h2>{t("privacy.accountsHeading")}</h2>
      <p>{t("privacy.accountsBody")}</p>
      <CookiePreferencesButton />
    </LegalPage>
  );
}
