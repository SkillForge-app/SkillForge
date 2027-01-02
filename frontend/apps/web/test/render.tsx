import { render as baseRender, type RenderOptions } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { LocaleProvider } from "@/lib/i18n/client";
import type { Locale } from "@/lib/i18n/config";

export * from "@testing-library/react";

/**
 * render() inside the LocaleProvider the root layout gives every page. The suites written before
 * P0-i18n assert the Arabic text, so they render in "ar"; pass { locale: "en" } for English.
 */
export function render(
  ui: ReactElement,
  { locale = "ar", ...options }: Omit<RenderOptions, "wrapper"> & { locale?: Locale } = {},
) {
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <LocaleProvider locale={locale}>{children}</LocaleProvider>
  );
  return baseRender(ui, { wrapper: Wrapper, ...options });
}
