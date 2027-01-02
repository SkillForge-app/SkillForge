/**
 * The site's languages (P0-i18n). English is the default, left to right; the header toggle
 * switches the whole site to Arabic, right to left. The choice lives in a cookie so the server
 * renders <html lang dir> and the text in the right language on the first paint.
 */
export const locales = ["en", "ar"] as const;
export type Locale = (typeof locales)[number];
export type Direction = "ltr" | "rtl";

export const defaultLocale: Locale = "en";

/** Read by the root layout on the server, written by the language toggle in the browser. */
export const localeCookie = "skillforge-locale";
/** One year, in seconds. */
export const localeCookieMaxAge = 60 * 60 * 24 * 365;

/** Anything that is not exactly "ar" (missing, old, tampered) is English. */
export function parseLocale(value: unknown): Locale {
  return value === "ar" ? "ar" : "en";
}

export function directionOf(locale: Locale): Direction {
  return locale === "ar" ? "rtl" : "ltr";
}

/** The BCP 47 tag for Intl (numbers, plural rules). ar-EG matches the site's Egyptian Arabic. */
export const intlLocale: Record<Locale, string> = { en: "en-US", ar: "ar-EG" };

/** Open Graph `og:locale`. */
export const openGraphLocale: Record<Locale, string> = { en: "en_US", ar: "ar_EG" };

/** The cookie the toggle writes. Secure on https; readable by the server on every route. */
export function localeCookieValue(locale: Locale, secure: boolean): string {
  return `${localeCookie}=${locale}; Path=/; Max-Age=${localeCookieMaxAge}; SameSite=Lax${secure ? "; Secure" : ""}`;
}
