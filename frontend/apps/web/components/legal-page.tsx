import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import LanguageToggle from "@/components/language-toggle";
import { getI18n } from "@/lib/i18n/server";

type LegalPageProps = {
  title: string;
  eyebrow: string;
  children: React.ReactNode;
};

export default async function LegalPage({ title, eyebrow, children }: LegalPageProps) {
  const { t } = await getI18n();
  return (
    <main className="legal-page">
      <header className="legal-header">
        <Link href="/" aria-label={t("common.homeLabel")}>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <LanguageToggle />
      </header>
      <article className="legal-content">
        <p className="legal-eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <div className="legal-body">{children}</div>
        <nav className="legal-links" aria-label={t("legal.linksLabel")}>
          <Link href="/terms">{t("legal.terms")}</Link>
          <Link href="/privacy">{t("legal.privacy")}</Link>
          <Link href="/source-policy">{t("legal.sourcePolicy")}</Link>
        </nav>
        <Link className="legal-back" href="/">
          <ArrowLeft size={16} className="flip-rtl" /> {t("legal.back")}
        </Link>
      </article>
    </main>
  );
}
