import type { Metadata } from "next";
import LegalPage from "@/components/legal-page";
import { getI18n } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getI18n();
  return {
    title: t("terms.metaTitle"),
    description: t("terms.metaDescription"),
    alternates: { canonical: "/terms" },
  };
}

export default async function TermsPage() {
  const { t } = await getI18n();
  return (
    <LegalPage title={t("terms.title")} eyebrow={t("terms.eyebrow")}>
      <p>{t("terms.intro")}</p>
      <h2>{t("terms.acceptableHeading")}</h2>
      <p>{t("terms.acceptableBody")}</p>
      <h2>{t("terms.ownershipHeading")}</h2>
      <p>{t("terms.ownershipBody")}</p>
    </LegalPage>
  );
}
