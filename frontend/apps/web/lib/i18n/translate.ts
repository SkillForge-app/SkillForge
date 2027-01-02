import ar from "@/messages/ar.json";
import en from "@/messages/en.json";
import { directionOf, intlLocale, type Direction, type Locale } from "./config";

/**
 * The dictionaries. en.json is the source of truth for the key types; ar.json must have the
 * same keys (typed here, and checked both ways by test/i18n-messages.test.ts).
 */
export type Messages = typeof en;
const arabic: Messages = ar;
export const dictionaries: Record<Locale, Messages> = { en, ar: arabic };

/** A plural entry: an object with `other`, plus the forms Intl.PluralRules gives the locale. */
export type PluralForms = Partial<Record<Intl.LDMLPluralRule, string>> & { other: string };

type Join<P extends string, K extends string> = P extends "" ? K : `${P}.${K}`;

/** Dotted paths to plain strings, for t(): "home.greeting". */
type StringPaths<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? Join<P, K>
    : T[K] extends { other: string }
      ? never
      : StringPaths<T[K], Join<P, K>>;
}[keyof T & string];

/** Dotted paths to plural entries, for plural(): "newSkill.characters". */
type PluralPaths<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? never
    : T[K] extends { other: string }
      ? Join<P, K>
      : PluralPaths<T[K], Join<P, K>>;
}[keyof T & string];

export type MessageKey = StringPaths<Messages>;
export type PluralKey = PluralPaths<Messages>;
export type Vars = Record<string, string | number>;

/** Fill {name} placeholders. An unknown placeholder stays as it is, so a missing value shows. */
export function interpolate(template: string, vars?: Vars): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (whole, name: string) =>
    name in vars ? String(vars[name]) : whole,
  );
}

function lookup(messages: Messages, key: string): unknown {
  let node: unknown = messages;
  for (const part of key.split(".")) {
    if (!node || typeof node !== "object") return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return node;
}

export type Translator = {
  locale: Locale;
  dir: Direction;
  /** The text for a key, with {placeholders} filled. A missing key shows the key itself. */
  t: (key: MessageKey, vars?: Vars) => string;
  /** The plural form for `count`; {count} is the plain number unless vars give another value. */
  plural: (key: PluralKey, count: number, vars?: Vars) => string;
  /** A number in the locale's digits (Arabic-Indic for ar-EG). */
  formatNumber: (value: number) => string;
};

const cache = new Map<Locale, Translator>();

export function createTranslator(locale: Locale): Translator {
  const cached = cache.get(locale);
  if (cached) return cached;
  const messages = dictionaries[locale];
  const rules = new Intl.PluralRules(intlLocale[locale]);
  const numbers = new Intl.NumberFormat(intlLocale[locale]);
  const translator: Translator = {
    locale,
    dir: directionOf(locale),
    t: (key, vars) => {
      const value = lookup(messages, key);
      return typeof value === "string" ? interpolate(value, vars) : key;
    },
    plural: (key, count, vars) => {
      const value = lookup(messages, key) as PluralForms | undefined;
      if (!value || typeof value !== "object") return key;
      const form = value[rules.select(count)] ?? value.other;
      return interpolate(form, { count, ...vars });
    },
    formatNumber: (value) => numbers.format(value),
  };
  cache.set(locale, translator);
  return translator;
}
