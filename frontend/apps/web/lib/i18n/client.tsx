"use client";

import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { defaultLocale, directionOf, localeCookieValue, type Locale } from "./config";
import { createTranslator, type Translator } from "./translate";

type I18nContextValue = Translator & {
  /** Save the choice in the cookie, switch <html lang dir> and every client text at once. */
  setLocale: (locale: Locale) => void;
};

const I18nContext = createContext<I18nContextValue | null>(null);

/** Apply a locale to the document right away, before React re-renders. */
export function applyDocumentLocale(locale: Locale) {
  const root = document.documentElement;
  root.lang = locale;
  root.dir = directionOf(locale);
}

export function saveLocaleCookie(locale: Locale) {
  document.cookie = localeCookieValue(locale, window.location.protocol === "https:");
}

/**
 * Gives every client component the locale the server rendered with (from the cookie, read in
 * the root layout). The toggle changes it in place; a server refresh with a new cookie wins.
 */
export function LocaleProvider({ locale, children }: { locale: Locale; children: ReactNode }) {
  const [current, setCurrent] = useState(locale);
  const [fromServer, setFromServer] = useState(locale);
  if (fromServer !== locale) {
    setFromServer(locale);
    setCurrent(locale);
  }

  const setLocale = useCallback((next: Locale) => {
    saveLocaleCookie(next);
    applyDocumentLocale(next);
    setCurrent(next);
  }, []);

  const value = useMemo(() => ({ ...createTranslator(current), setLocale }), [current, setLocale]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

const fallback: I18nContextValue = {
  ...createTranslator(defaultLocale),
  setLocale: (next) => {
    saveLocaleCookie(next);
    applyDocumentLocale(next);
  },
};

/** The active locale's translator. Outside a provider (global-error) it is the default, English. */
export function useI18n(): I18nContextValue {
  return useContext(I18nContext) ?? fallback;
}
