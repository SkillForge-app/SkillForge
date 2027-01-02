import { beforeEach, describe, expect, it, vi } from "vitest";

const { getI18n, getPublicRegistrySkill, listPublicRegistrySkills } = vi.hoisted(() => ({
  getI18n: vi.fn(),
  getPublicRegistrySkill: vi.fn(),
  listPublicRegistrySkills: vi.fn(),
}));

vi.mock("@/lib/i18n/server", () => ({ getI18n }));
vi.mock("@/lib/server-registry", () => ({
  getPublicRegistrySkill,
  listPublicRegistrySkills,
}));

import SkillDetailPage, { generateMetadata } from "@/app/library/[skillId]/page";
import sitemap from "@/app/sitemap";

describe("registry SEO metadata", () => {
  beforeEach(() => {
    getI18n.mockReset();
    getPublicRegistrySkill.mockReset();
    listPublicRegistrySkills.mockReset();
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://demo.example");
    getI18n.mockResolvedValue({
      t: (key: string) =>
        key === "skillDetail.notFoundTitle"
          ? "This skill doesn't exist"
          : key === "skillDetail.metaDescription"
            ? "Details of the skills published on SkillForge."
            : key,
    });
  });

  it("builds sitemap entries from public registry skills using the configured origin", async () => {
    listPublicRegistrySkills.mockResolvedValue([
      {
        id: "public skill",
        name: "Public skill",
        description: "Public summary",
        is_public: true,
        created_at: "2026-12-31T00:00:00Z",
      },
    ]);

    const entries = await sitemap();

    expect(entries.map((entry) => entry.url)).toEqual([
      "https://demo.example",
      "https://demo.example/library",
      "https://demo.example/library/public%20skill",
    ]);
  });

  it("does not invent a sitemap domain when the site origin is unset", async () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "");

    await expect(sitemap()).resolves.toEqual([]);
    expect(listPublicRegistrySkills).not.toHaveBeenCalled();
  });

  it("uses the registry skill name and description for page metadata", async () => {
    getPublicRegistrySkill.mockResolvedValue({
      id: "public-skill",
      name: "Public skill",
      description: "A real registry description.",
      is_public: true,
      created_at: "2026-12-31T00:00:00Z",
    });

    const metadata = await generateMetadata({
      params: Promise.resolve({ skillId: "public-skill" }),
    });

    expect(metadata.title).toBe("Public skill");
    expect(metadata.description).toBe("A real registry description.");
    expect(metadata.openGraph).toMatchObject({
      title: "Public skill",
      description: "A real registry description.",
    });
  });

  it("uses localized fallback metadata and marks unavailable skills noindex", async () => {
    getPublicRegistrySkill.mockResolvedValue(null);

    const metadata = await generateMetadata({
      params: Promise.resolve({ skillId: "private-skill" }),
    });

    expect(metadata.robots).toEqual({ index: false, follow: false });
    expect(metadata.title).toBe("This skill doesn't exist");
    expect(metadata.description).toBe("Details of the skills published on SkillForge.");
  });

  it("keeps the page route component available", () => {
    expect(SkillDetailPage).toBeTypeOf("function");
  });
});
