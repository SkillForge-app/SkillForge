import type { ApiClient } from "./client";
import type { components, paths } from "./schema";

type ValidateInput =
  paths["/api/v1/specs/validate"]["post"]["requestBody"]["content"]["application/json"];
type CreateVersionInput =
  paths["/api/v1/projects/{project_id}/versions"]["post"]["requestBody"]["content"]["application/json"];

export type SpecVersion = components["schemas"]["SpecVersionResponse"];
export type SpecValidation = components["schemas"]["SpecValidationResponse"];

export const specsApi = (client: ApiClient) => ({
  validate: (spec: Record<string, unknown>, signal?: AbortSignal) =>
    client.POST("/api/v1/specs/validate", { body: { spec } satisfies ValidateInput, signal }),

  listVersions: (projectId: string, signal?: AbortSignal) =>
    client.GET("/api/v1/projects/{project_id}/versions", {
      params: { path: { project_id: projectId } },
      signal,
    }),

  createVersion: (projectId: string, spec: Record<string, unknown>, signal?: AbortSignal) =>
    client.POST("/api/v1/projects/{project_id}/versions", {
      params: { path: { project_id: projectId } },
      body: { spec } satisfies CreateVersionInput,
      signal,
    }),
});
