// P0-i18n: the site is English unless the skillforge-locale cookie says "ar". Suites that check
// the Arabic text set the cookie before the first page load, as the header toggle would.
import type { BrowserContext } from "@playwright/test";

export type Locale = "en" | "ar";

export async function setLocaleCookie(
  context: BrowserContext,
  baseURL: string | undefined,
  locale: Locale,
) {
  await context.addCookies([{ name: "skillforge-locale", value: locale, url: baseURL! }]);
}
