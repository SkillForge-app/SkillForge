import type { MetadataRoute } from "next";
import { listPublicRegistrySkills } from "@/lib/server-registry";

export const dynamic = "force-dynamic";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const baseUrl = process.env.NEXT_PUBLIC_SITE_URL ?? "https://skillforge.app";
  let skills: Awaited<ReturnType<typeof listPublicRegistrySkills>> = [];

  try {
    skills = await listPublicRegistrySkills();
  } catch {
    // Keep the stable public routes when the registry is temporarily unavailable.
  }

  return [
    {
      url: baseUrl,
      changeFrequency: "weekly",
      priority: 1,
    },
    {
      url: `${baseUrl}/library`,
      changeFrequency: "daily",
      priority: 0.8,
    },
    ...skills.map((skill) => ({
      url: `${baseUrl}/library/${encodeURIComponent(skill.id)}`,
      lastModified: new Date(skill.created_at),
      changeFrequency: "weekly" as const,
      priority: 0.7,
    })),
  ];
}
