import { beforeEach, describe, expect, it, vi } from "vitest";

const { getPublicRegistrySkill, listPublicRegistrySkills } = vi.hoisted(() => ({
  getPublicRegistrySkill: vi.fn(),
  listPublicRegistrySkills: vi.fn(),
}));

vi.mock("@/lib/server-registry", () => ({
  getPublicRegistrySkill,
  listPublicRegistrySkills,
}));

import SkillDetailPage, { generateMetadata } from "@/app/library/[skillId]/page";
import sitemap from "@/app/sitemap";

describe("registry SEO metadata", () => {
  beforeEach(() => {
    getPublicRegistrySkill.mockReset();
    listPublicRegistrySkills.mockReset();
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://demo.example");
  });

  it("builds sitemap entries from public registry skills", async () => {
    listPublicRegistrySkills.mockResolvedValue([
      {
        id: "public-skill",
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
      "https://demo.example/library/public-skill",
    ]);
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

  it("marks unavailable or private skills as noindex", async () => {
    getPublicRegistrySkill.mockResolvedValue(null);

    const metadata = await generateMetadata({
      params: Promise.resolve({ skillId: "private-skill" }),
    });

    expect(metadata.robots).toEqual({ index: false, follow: false });
    expect(metadata.title).toBe("المهارة غير متاحة");
  });

  it("keeps the page route component available", () => {
    expect(SkillDetailPage).toBeTypeOf("function");
  });
});
