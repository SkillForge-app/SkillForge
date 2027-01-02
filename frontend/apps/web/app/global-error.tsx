"use client";

import { directionOf, localeCookie, parseLocale } from "@/lib/i18n/config";
import { createTranslator } from "@/lib/i18n/translate";

// Replaces the root layout, so there is no LocaleProvider here: read the cookie directly.
function documentLocale() {
  if (typeof document === "undefined") return parseLocale(null);
  const match = document.cookie.match(new RegExp(`(?:^|; )${localeCookie}=([^;]*)`));
  return parseLocale(match?.[1]);
}

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const locale = documentLocale();
  const { t } = createTranslator(locale);
  return (
    <html lang={locale} dir={directionOf(locale)}>
      <body>
        <main
          style={{
            minHeight: "100vh",
            display: "grid",
            placeItems: "center",
            padding: 24,
            background: "#faf9f6",
            color: "#252521",
            fontFamily: "Arial, sans-serif",
          }}
        >
          <section
            role="alert"
            style={{
              maxWidth: 480,
              padding: 32,
              border: "1px solid #e8e6df",
              borderRadius: 16,
              background: "#fff",
              textAlign: "center",
            }}
          >
            <span
              aria-hidden="true"
              style={{
                display: "grid",
                width: 44,
                height: 44,
                margin: "0 auto 18px",
                placeItems: "center",
                borderRadius: 14,
                background: "#f8e9e5",
                color: "#9c463d",
                fontSize: 22,
                fontWeight: 700,
              }}
            >
              !
            </span>
            <h1 style={{ margin: "0 0 10px", fontSize: 22 }}>
              {t("routeStates.globalError.title")}
            </h1>
            <p style={{ margin: "0 0 22px", color: "#77756c", lineHeight: 1.8 }}>
              {t("routeStates.globalError.description")}
            </p>
            {error.digest && (
              <p style={{ margin: "-10px 0 18px", color: "#68675f", fontSize: 12 }}>
                {t("routeStates.globalError.reference")} <code>{error.digest}</code>
              </p>
            )}
            <button
              type="button"
              onClick={reset}
              style={{
                minHeight: 42,
                padding: "0 18px",
                border: 0,
                borderRadius: 9,
                background: "#575a45",
                color: "white",
                font: "inherit",
                cursor: "pointer",
              }}
            >
              {t("routeStates.globalError.retry")}
            </button>
          </section>
        </main>
      </body>
    </html>
  );
}
