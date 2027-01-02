"use client";

import Link from "next/link";
import { ArrowLeft, Search } from "lucide-react";
import { useI18n } from "@/lib/i18n/client";

export default function NotFound() {
  const { t } = useI18n();
  return (
    <main className="route-state-page">
      <section className="route-state-card">
        <span className="route-state-icon" aria-hidden="true">
          <Search size={20} />
        </span>
        <p className="route-state-eyebrow">404</p>
        <h1>{t("routeStates.notFound.title")}</h1>
        <p className="route-state-description">{t("routeStates.notFound.description")}</p>
        <div className="route-state-actions">
          <Link href="/" className="route-state-primary">
            <ArrowLeft size={16} className="flip-rtl" /> {t("routeStates.notFound.home")}
          </Link>
          <Link href="/library">{t("routeStates.notFound.library")}</Link>
        </div>
      </section>
    </main>
  );
}
