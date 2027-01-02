"use client";

import Link from "next/link";
import { useI18n } from "@/lib/i18n/client";

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const { t } = useI18n();
  return (
    <main className="route-state-page">
      <section className="route-state-card" role="alert">
        <span className="route-state-icon route-state-icon-error" aria-hidden="true">
          !
        </span>
        <p className="route-state-eyebrow">{t("routeStates.error.eyebrow")}</p>
        <h1>{t("routeStates.error.title")}</h1>
        <p className="route-state-description">{t("routeStates.error.description")}</p>
        {error.digest && (
          <p className="route-state-reference">
            {t("routeStates.error.reference")} <code>{error.digest}</code>
          </p>
        )}
        <div className="route-state-actions">
          <button type="button" onClick={reset}>
            {t("routeStates.error.retry")}
          </button>
          <Link href="/">{t("routeStates.error.home")}</Link>
        </div>
      </section>
    </main>
  );
}
