"use client";

import { useRouter } from "next/navigation";
import { useI18n } from "@/lib/i18n/client";

/**
 * The EN / Arabic switch in the header. The label is the other language, in that language (so it carries
 * that `lang`), which is how people look for it. Switching keeps what was typed on the page:
 * client text changes in place, and a refresh re-renders the server parts (titles, fallbacks)
 * with the new cookie.
 */
export default function LanguageToggle({ className }: { className?: string }) {
  const { locale, t, setLocale } = useI18n();
  const router = useRouter();
  const next = locale === "ar" ? "en" : "ar";
  return (
    <button
      type="button"
      className={`language-toggle${className ? ` ${className}` : ""}`}
      title={t("language.switchTitle")}
      data-testid="language-toggle"
      onClick={() => {
        setLocale(next);
        router.refresh?.();
      }}
    >
      <span lang={next}>{t("language.toggle")}</span>
    </button>
  );
}
