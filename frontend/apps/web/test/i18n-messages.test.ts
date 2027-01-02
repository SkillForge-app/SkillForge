import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import en from "@/messages/en.json";
import { directionOf, localeCookieValue, parseLocale } from "@/lib/i18n/config";
import { createTranslator, interpolate } from "@/lib/i18n/translate";

type Tree = { [key: string]: string | Tree };
const pluralForms = new Set(["zero", "one", "two", "few", "many", "other"]);
const isPlural = (node: Tree) =>
  "other" in node && Object.keys(node).every((key) => pluralForms.has(key));

/** key -> value for every leaf; a plural entry is one leaf whose value is its forms. */
function flatten(tree: Tree, prefix = ""): Map<string, string | Tree> {
  const out = new Map<string, string | Tree>();
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string" || isPlural(value)) out.set(path, value);
    else for (const [k, v] of flatten(value, path)) out.set(k, v);
  }
  return out;
}

const placeholders = (value: string | Tree): string[] =>
  [
    ...new Set(
      (typeof value === "string" ? [value] : Object.values(value as Record<string, string>))
        .join(" ")
        .match(/\{\w+\}/g) ?? [],
    ),
  ].sort();

const flatEn = flatten(en as Tree);
const flatAr = flatten(ar as Tree);
const arabic = /[\u0600-\u06FF]/;

describe("P0-i18n dictionaries", () => {
  it("en and ar have exactly the same keys", () => {
    expect([...flatAr.keys()].sort()).toEqual([...flatEn.keys()].sort());
  });

  it("a key is plain text in both or a plural entry in both, with the same placeholders", () => {
    for (const [key, value] of flatEn) {
      const other = flatAr.get(key)!;
      expect(typeof other, key).toBe(typeof value);
      // {count} is filled by plural(); Arabic forms may spell the number out ("حرف واحد").
      const strip = (names: string[]) => names.filter((name) => name !== "{count}");
      expect(strip(placeholders(other)), key).toEqual(strip(placeholders(value)));
    }
  });

  it("each plural entry has every form its language's plural rules can pick", () => {
    const formsFor = (locale: string) =>
      new Intl.PluralRules(locale).resolvedOptions().pluralCategories as string[];
    for (const [flat, locale] of [
      [flatEn, "en-US"],
      [flatAr, "ar-EG"],
    ] as const) {
      for (const [key, value] of flat) {
        if (typeof value === "string") continue;
        expect(Object.keys(value).sort(), `${locale} ${key}`).toEqual([...formsFor(locale)].sort());
      }
    }
  });

  it("no value is empty, and English has no Arabic except the toggle's own label", () => {
    for (const [flat, name] of [
      [flatEn, "en"],
      [flatAr, "ar"],
    ] as const) {
      for (const [key, value] of flat) {
        const texts = typeof value === "string" ? [value] : Object.values(value as Tree);
        for (const text of texts) expect(String(text).trim(), `${name} ${key}`).not.toBe("");
      }
    }
    for (const [key, value] of flatEn) {
      if (key === "language.toggle") continue;
      expect(JSON.stringify(value), key).not.toMatch(arabic);
    }
    expect(en.language.toggle).toBe("عربي");
    expect(ar.language.toggle).toBe("EN");
  });
});

describe("P0-i18n translator", () => {
  it("fills placeholders and leaves unknown ones visible", () => {
    expect(interpolate("Hi {name},", { name: "Mona" })).toBe("Hi Mona,");
    expect(interpolate("Hi {name},", {})).toBe("Hi {name},");
  });

  it("t() looks up dotted keys in the locale, and a missing key shows itself", () => {
    expect(createTranslator("en").t("home.greetingNamed", { name: "Mona" })).toBe("Hi Mona,");
    expect(createTranslator("ar").t("home.greetingNamed", { name: "منى" })).toBe("أهلًا منى،");
    // @ts-expect-error: not a key; the types refuse it, and at runtime it shows the key.
    expect(createTranslator("en").t("home.nope")).toBe("home.nope");
  });

  it("uses the full Arabic plural forms and the English one/other", () => {
    const { plural: arPlural } = createTranslator("ar");
    expect([0, 1, 2, 3, 11, 100].map((n) => arPlural("newSkill.characters", n))).toEqual([
      "0 حرف",
      "حرف واحد",
      "حرفان",
      "3 أحرف",
      "11 حرفًا",
      "100 حرف",
    ]);
    const { plural: enPlural } = createTranslator("en");
    expect(enPlural("newSkill.characters", 1)).toBe("1 character");
    expect(enPlural("newSkill.characters", 0)).toBe("0 characters");
    expect(enPlural("questions.count", 3)).toBe("3 questions");
  });

  it("formats numbers in the locale's digits", () => {
    expect(createTranslator("en").formatNumber(12)).toBe("12");
    expect(createTranslator("ar").formatNumber(12)).toBe("١٢");
  });

  it("reads only ar from the cookie; anything else is English, left to right", () => {
    expect(parseLocale("ar")).toBe("ar");
    for (const value of [undefined, null, "", "en", "AR", "fr", "ar-EG"]) {
      expect(parseLocale(value)).toBe("en");
    }
    expect(directionOf("ar")).toBe("rtl");
    expect(directionOf("en")).toBe("ltr");
    expect(localeCookieValue("ar", true)).toBe(
      "skillforge-locale=ar; Path=/; Max-Age=31536000; SameSite=Lax; Secure",
    );
    expect(localeCookieValue("en", false)).not.toContain("Secure");
  });
});

describe("P0-i18n pages moved to the dictionaries", () => {
  // Every page and component. lib/ holds no UI text except the error catalogue, which has a
  // catalogue per language (lib/api/errors.ts), so it is left out.
  const root = resolve(__dirname, "..");
  const moved = [
    ...["app", "components"].flatMap((dir) =>
      readdirSync(resolve(root, dir), { recursive: true, encoding: "utf8" })
        .filter((file) => /\.tsx?$/.test(file))
        .map((file) => `${dir}/${file.replaceAll("\\", "/")}`),
    ),
    ...readdirSync(resolve(root, "lib"), { recursive: true, encoding: "utf8" })
      .filter((file) => /\.tsx?$/.test(file) && !/api[\\/]errors\.ts$/.test(file))
      .map((file) => `lib/${file.replaceAll("\\", "/")}`),
  ].sort();

  it("finds the pages", () => {
    expect(moved).toContain("app/page.tsx");
    expect(moved).toContain("app/skills/jobs/[jobId]/result/result-view.tsx");
    expect(moved).toContain("components/legal-page.tsx");
    expect(moved).not.toContain("lib/api/errors.ts");
  });

  const source = (file: string) => readFileSync(resolve(__dirname, "..", file), "utf8");

  it.each(moved)("%s has no Arabic text and no dir of its own", (file) => {
    let code = source(file);
    if (file === "app/skills/new/page.tsx") {
      // The one exception: the request text sent for analysis stays Arabic (measured prompts).
      code = code.replace(/const requestKindLabels[\s\S]*?\};/, "").replace(/"مهارة"/, "");
      code = code.replace(/`نوع المهارة: /, "`");
    }
    expect(code).not.toMatch(arabic);
    expect(code).not.toMatch(/dir="rtl"/);
  });

  it("keeps the Arabic request prefix sent for analysis unchanged", () => {
    const code = source("app/skills/new/page.tsx");
    expect(code).toContain("const request = `نوع المهارة: ${selectedKind}\\n\\n${cleanDescription}`;");
    expect(code).toContain('role: "دور وظيفي"');
    expect(code).toContain('task: "مهمة"');
    expect(code).toContain('workflow: "سير عمل"');
  });
});
