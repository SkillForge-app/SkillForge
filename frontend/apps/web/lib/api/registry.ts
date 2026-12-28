import type { ApiClient } from "./client";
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
