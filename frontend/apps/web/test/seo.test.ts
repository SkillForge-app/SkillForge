import { afterEach, describe, expect, it, vi } from "vitest";

// The root layout reads the locale cookie (P0-i18n). No cookie: English.
const requestCookies = vi.hoisted(() => new Map<string, string>());
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) =>
      requestCookies.has(name) ? { name, value: requestCookies.get(name)! } : undefined,
  }),
}));

import robots from "@/app/robots";
import { isIndexable, requireSiteUrl, rootRobots, siteUrl, skillCanonical } from "@/lib/site";

afterEach(() => {
  requestCookies.clear();
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("P0-8 robots()", () => {
  it("disallows everything and lists no sitemap when NEXT_PUBLIC_INDEXABLE is unset", () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://staging.example.org");
    vi.stubEnv("NEXT_PUBLIC_INDEXABLE", undefined);
    expect(robots()).toEqual({ rules: { userAgent: "*", disallow: "/" } });
  });

  it.each(["false", "1", "TRUE", "yes", ""])("is noindex for NEXT_PUBLIC_INDEXABLE=%j", (value) => {
    vi.stubEnv("NEXT_PUBLIC_INDEXABLE", value);
    expect(isIndexable()).toBe(false);
    expect(robots()).toEqual({ rules: { userAgent: "*", disallow: "/" } });
  });

  it("allows crawling and points at the site's own sitemap when indexable", () => {
    vi.stubEnv("NEXT_PUBLIC_INDEXABLE", "true");
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://skillforge.example.org/");
    expect(robots()).toEqual({
      rules: {
        userAgent: "*",
        allow: "/",
        disallow: ["/account", "/admin", "/auth/", "/my/", "/skills/"],
      },
      sitemap: "https://skillforge.example.org/sitemap.xml",
    });
  });

  it("never falls back to another domain: no site URL, no sitemap line", () => {
    vi.stubEnv("NEXT_PUBLIC_INDEXABLE", "true");
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", undefined);
    const result = robots();
    expect(result).not.toHaveProperty("sitemap");
    expect(JSON.stringify(result)).not.toContain("skillforge.app");
  });
});

describe("P0-8 site URL", () => {
  it("trims the value and drops trailing slashes", () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "  https://56-228-58-27.sslip.io//  ");
    expect(siteUrl()).toBe("https://56-228-58-27.sslip.io");
  });

  it("is undefined when unset or blank", () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", undefined);
    expect(siteUrl()).toBeUndefined();
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "   ");
    expect(siteUrl()).toBeUndefined();
  });

  it.each([undefined, "", "   "])("a production build fails without it (%j)", (value) => {
    expect(() => requireSiteUrl(value, false)).toThrow(/NEXT_PUBLIC_SITE_URL is required/);
  });

  it.each([
    ["not a url", /is not a URL/],
    ["ftp://example.org", /must be http or https/],
    ["https://example.org/app", /origin only/],
    ["https://example.org/?x=1", /origin only/],
    ["https://example.org/#top", /origin only/],
  ])("a production build fails on %j", (value, message) => {
    expect(() => requireSiteUrl(value, false)).toThrow(message);
  });

  it("accepts the CI and staging origins", () => {
    expect(requireSiteUrl("http://localhost:3000", false)).toBe("http://localhost:3000");
    expect(requireSiteUrl("https://56-228-58-27.sslip.io/", false)).toBe(
      "https://56-228-58-27.sslip.io",
    );
  });

  it("an indexable build needs https", () => {
    expect(() => requireSiteUrl("http://skillforge.example.org", true)).toThrow(/needs an https/);
    expect(requireSiteUrl("https://skillforge.example.org", true)).toBe(
      "https://skillforge.example.org",
    );
  });
});

describe("P0-8 page metadata", () => {
  it("the root layout is noindex, nofollow unless indexable, and sets no canonical", async () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://staging.example.org");
    vi.stubEnv("NEXT_PUBLIC_INDEXABLE", undefined);
    expect(rootRobots()).toEqual({ index: false, follow: false });
    const metadata = await (await import("@/app/layout")).generateMetadata();
    expect(metadata.robots).toEqual({ index: false, follow: false });
    expect(metadata.alternates).toBeUndefined();
    expect(metadata.metadataBase?.toString()).toBe("https://staging.example.org/");
  });

  it("the root layout is index, follow when indexable", async () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://skillforge.example.org");
    vi.stubEnv("NEXT_PUBLIC_INDEXABLE", "true");
    const metadata = await (await import("@/app/layout")).generateMetadata();
    expect(metadata.robots).toEqual({ index: true, follow: true });
  });

  it("the root layout has no metadataBase, and no fallback domain, without a site URL", async () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", undefined);
    const metadata = await (await import("@/app/layout")).generateMetadata();
    expect(metadata.metadataBase).toBeUndefined();
  });

  it("the root layout's text is English without a locale cookie", async () => {
    const metadata = await (await import("@/app/layout")).generateMetadata();
    expect(metadata.title).toEqual({
      default: "SkillForge — Build your AI skills",
      template: "%s | SkillForge",
    });
    expect(metadata.description).toBe("Turn your ideas into AI skills, step by step.");
    expect(metadata.openGraph).toMatchObject({ locale: "en_US" });
  });

  it("the root layout's text is Arabic with the ar locale cookie", async () => {
    requestCookies.set("skillforge-locale", "ar");
    const metadata = await (await import("@/app/layout")).generateMetadata();
    expect(metadata.title).toEqual({
      default: "SkillForge — ابنِ مهاراتك الذكية",
      template: "%s | SkillForge",
    });
    expect(metadata.openGraph).toMatchObject({ locale: "ar_EG" });
    expect(metadata.twitter).toMatchObject({ title: "SkillForge — ابنِ مهاراتك الذكية" });
  });

  it("the library and each skill page have their own canonical", async () => {
    const library = await import("@/app/library/layout");
    expect(library.metadata.alternates).toEqual({ canonical: "/library" });

    const skill = await import("@/app/library/[skillId]/layout");
    const meta = await skill.generateMetadata({
      params: Promise.resolve({ skillId: "code-review" }),
    });
    expect(meta.alternates).toEqual({ canonical: "/library/code-review" });
  });

  it("a skill canonical is encoded once, whether or not the id arrives encoded", () => {
    expect(skillCanonical("weekly report")).toBe("/library/weekly%20report");
    expect(skillCanonical("weekly%20report")).toBe("/library/weekly%20report");
    expect(skillCanonical("100%")).toBe("/library/100%25");
  });

  it("the legal pages have their own canonical", async () => {
    const privacy = await import("@/app/privacy/page");
    const terms = await import("@/app/terms/page");
    const sourcePolicy = await import("@/app/source-policy/page");
    expect((await privacy.generateMetadata()).alternates).toEqual({ canonical: "/privacy" });
    expect((await terms.generateMetadata()).alternates).toEqual({ canonical: "/terms" });
    expect((await sourcePolicy.generateMetadata()).alternates).toEqual({
      canonical: "/source-policy",
    });
  });

  it("the legal and library titles follow the locale cookie, with one | SkillForge", async () => {
    const terms = await import("@/app/terms/page");
    const library = await import("@/app/library/page");
    expect((await terms.generateMetadata()).title).toBe("Terms of use");
    expect((await library.generateMetadata()).title).toBe("Skill library");
    requestCookies.set("skillforge-locale", "ar");
    expect((await terms.generateMetadata()).title).toBe("شروط الاستخدام");
    expect((await library.generateMetadata()).title).toBe("مكتبة المهارات");
  });
});

describe("P2-1 admin pages", () => {
  it("are never indexed and take their title from the locale", async () => {
    const admin = await import("@/app/admin/layout");
    requestCookies.delete("skillforge-locale");
    expect(await admin.generateMetadata()).toEqual({
      title: "Admin",
      robots: { index: false, follow: false },
    });
    requestCookies.set("skillforge-locale", "ar");
    expect((await admin.generateMetadata()).title).toBe("لوحة الإشراف");
    requestCookies.delete("skillforge-locale");
  });
});
