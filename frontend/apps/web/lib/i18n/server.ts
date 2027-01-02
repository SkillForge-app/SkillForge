import { cookies } from "next/headers";
import { localeCookie, parseLocale, type Locale } from "./config";
import { createTranslator, type Translator } from "./translate";

/**
 * The locale of this request, from the cookie the language toggle writes. Server Components only:
 * reading cookies makes the route render per request, which is what lets the first paint already
 * be in the chosen language and direction.
 */
export async function getLocale(): Promise<Locale> {
  const store = await cookies();
  return parseLocale(store.get(localeCookie)?.value);
}

export async function getI18n(): Promise<Translator> {
  return createTranslator(await getLocale());
}
