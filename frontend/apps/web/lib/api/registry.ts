import type { ApiClient } from "./client";
import { downloadZip } from "./download";
import type { RegistryPackagePlatform } from "@/lib/platforms";
import type { components, paths } from "./schema";

type RegistryListQuery = paths["/api/v1/registry/skills"]["get"]["parameters"]["query"];
type RegistrySearchQuery = paths["/api/v1/registry/skills/search"]["get"]["parameters"]["query"];
export type RegistrySkill = components["schemas"]["SkillResponse"];
export type RegistrySkillVersion = components["schemas"]["SkillVersionResponse"];
export type RegistryRatingSummary = components["schemas"]["RatingSummary"];

export const registryApi = (client: ApiClient) => ({
  listPublic: (query: RegistryListQuery, signal?: AbortSignal) =>
    client.GET("/api/v1/registry/skills", { params: { query }, signal }),

  searchPublic: (query: RegistrySearchQuery, signal?: AbortSignal) =>
    client.GET("/api/v1/registry/skills/search", { params: { query }, signal }),

  get: (skillId: string, signal?: AbortSignal) =>
    client.GET("/api/v1/registry/skills/{skill_id}", {
      params: { path: { skill_id: skillId } },
      signal,
    }),

  listMine: (query: RegistryListQuery, signal?: AbortSignal) =>
    client.GET("/api/v1/registry/skills/mine", { params: { query }, signal }),

  listVersions: (skillId: string, signal?: AbortSignal) =>
    client.GET("/api/v1/registry/skills/{skill_id}/versions", {
      params: { path: { skill_id: skillId }, query: { limit: 100, offset: 0 } },
      signal,
    }),

  ratingSummary: (skillId: string, versionId: string, signal?: AbortSignal) =>
    client.GET("/api/v1/registry/skills/{skill_id}/versions/{version_id}/ratings/summary", {
      params: { path: { skill_id: skillId, version_id: versionId } },
      signal,
    }),
});

/**
 * Download a published version's package for one platform:
 * GET /api/v1/registry/skills/{skill_id}/versions/{version_number}/package?platform=...
 * Needs sign-in. Throws ApiRequestError on 401, 404, 409, 410, 422 and the rest.
 */
export async function downloadRegistryPackage(
  skillId: string,
  versionNumber: number,
  platform: RegistryPackagePlatform,
) {
  const query = new URLSearchParams({ platform });
  await downloadZip(
    `/api/v1/registry/skills/${encodeURIComponent(skillId)}/versions/${versionNumber}/package?${query}`,
    `skill-${skillId}-v${versionNumber}-${platform}.zip`,
    "Registry package download failed",
  );
}
