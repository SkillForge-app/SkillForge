"use client";

import { useI18n } from "@/lib/i18n/client";
import type { MessageKey } from "@/lib/i18n/translate";

/** One message in the active locale, for Server Components such as Suspense fallbacks. */
export default function Translated({ k }: { k: MessageKey }) {
  return useI18n().t(k);
}
