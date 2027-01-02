import type { ReactNode } from "react";
import CookieConsent from "@/components/cookie-consent";
import ThemeScript from "@/components/theme-script";
import { directionOf, type Locale } from "@/lib/i18n/config";
import { LocaleProvider } from "@/lib/i18n/client";

/**
 * The <html> of every page. `lang` and `dir` come from the locale cookie the server read, so the
 * first paint is already in the chosen language and direction (no flash, no script needed).
 */
export default function RootDocument({
  locale,
  children,
}: {
  locale: Locale;
  children: ReactNode;
}) {
  return (
    // suppressHydrationWarning: the theme script changes <html> before React hydrates it.
    <html lang={locale} dir={directionOf(locale)} suppressHydrationWarning>
      {/* eslint-disable-next-line @next/next/no-head-element -- the root layout's own <head> */}
      <head>
        <ThemeScript />
      </head>
      <body>
        <LocaleProvider locale={locale}>
          {children}
          <CookieConsent />
        </LocaleProvider>
      </body>
    </html>
  );
}
