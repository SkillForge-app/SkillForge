import type { MetadataRoute } from "next";

const previewSkillIds = [
  "code-review",
  "meeting-notes",
  "content-editor",
  "api-documentation",
  "research-brief",
  "requirements-helper",
  "test-case-writer",
  "weekly-report",
];

export default function sitemap(): MetadataRoute.Sitemap {
  const baseUrl = process.env.NEXT_PUBLIC_SITE_URL ?? "https://skillforge.app";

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
    ...previewSkillIds.map((id) => ({
      url: `${baseUrl}/library/${id}`,
      changeFrequency: "weekly" as const,
      priority: 0.7,
    })),
  ];
}

