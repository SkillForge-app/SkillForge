import Link from "next/link";
import { ArrowRight } from "lucide-react";

type LegalPageProps = {
  title: string;
  eyebrow: string;
  children: React.ReactNode;
};

export default function LegalPage({ title, eyebrow, children }: LegalPageProps) {
  return (
    <main className="legal-page" dir="rtl">
      <header className="legal-header">
        <Link href="/" aria-label="skillforge. الرئيسية">
          skillforge<span className="brand-period">.</span>
        </Link>
      </header>
      <article className="legal-content">
        <p className="legal-eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <div className="legal-body">{children}</div>
        <nav className="legal-links" aria-label="روابط قانونية">
          <Link href="/terms">الشروط</Link>
          <Link href="/privacy">الخصوصية</Link>
          <Link href="/source-policy">المصادر والكشط</Link>
        </nav>
        <Link className="legal-back" href="/">
          <ArrowRight size={16} /> العودة للرئيسية
        </Link>
      </article>
    </main>
  );
}
