import { createApiClient } from "@/lib/api/client";
import { registryApi, type RegistrySkill } from "@/lib/api/registry";

// Cloudflare previews set API_INTERNAL_URL to the staging origin at build time. On the
// standalone server, leave it unset so requests use the same-origin Next.js API rewrite.
const internalOrigin =
  process.env.API_INTERNAL_URL ??
  process.env.FRONTEND_INTERNAL_URL ??
  `http://127.0.0.1:${process.env.PORT ?? "3000"}`;
const registry = registryApi(createApiClient(internalOrigin));
const pageSize = 100;
const sitemapLimit = 50_000;

export async function listPublicRegistrySkills(): Promise<RegistrySkill[]> {
  const skills: RegistrySkill[] = [];

  for (let offset = 0; skills.length < sitemapLimit; offset += pageSize) {
    const result = await registry.listPublic(
      { limit: pageSize, offset },
      AbortSignal.timeout(5000),
    );
    if (!result.response.ok || result.error || !result.data) break;

    const page = result.data.filter((skill) => skill.is_public);
    skills.push(...page);
    if (result.data.length < pageSize) break;
  }

  return skills.slice(0, sitemapLimit);
}

export async function getPublicRegistrySkill(skillId: string): Promise<RegistrySkill | null> {
  try {
    const result = await registry.get(skillId, AbortSignal.timeout(5000));
    if (!result.response.ok || result.error || !result.data?.is_public) return null;
    return result.data;
  } catch {
    return null;
  }
}
