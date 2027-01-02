import type { Metadata } from "next";
import LegalPage from "@/components/legal-page";
import { getI18n } from "@/lib/i18n/server";

const removalRequestUrl =
  "https://github.com/SkillForge-app/SkillForge/issues/new?template=content-removal.yml";

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getI18n();
  return {
    title: t("sourcePolicy.metaTitle"),
    description: t("sourcePolicy.metaDescription"),
    alternates: { canonical: "/source-policy" },
  };
}

export default async function SourcePolicyPage() {
  const { t } = await getI18n();
  return (
    <LegalPage title={t("sourcePolicy.title")} eyebrow={t("sourcePolicy.eyebrow")}>
      <p>{t("sourcePolicy.intro")}</p>

      <h2>{t("sourcePolicy.allowHeading")}</h2>
      <p>{t("sourcePolicy.allowBody")}</p>

      <h2>{t("sourcePolicy.removalHeading")}</h2>
      <p>{t("sourcePolicy.removalBody")}</p>
      <p>{t("sourcePolicy.removalNote")}</p>
      <p>
        <a href={removalRequestUrl} target="_blank" rel="noopener noreferrer">
          {t("sourcePolicy.removalLink")}
        </a>
      </p>

      <h2>{t("sourcePolicy.accuracyHeading")}</h2>
      <p>{t("sourcePolicy.accuracyBody")}</p>
    </LegalPage>
  );
}
