import type { ApiClient } from "./client";
import type { paths } from "./schema";

type RepositoryCreateInput =
  paths["/api/v1/projects/{project_id}/repositories"]["post"]["requestBody"]["content"]["application/json"];
type RepositoryUpdateContractInput =
  paths["/api/v1/repositories/{repository_id}"]["patch"]["requestBody"]["content"]["application/json"];
// Backend confirms these required values cannot be cleared with null. The OpenAPI snapshot is too permissive.
type RepositoryUpdateInput = Omit<RepositoryUpdateContractInput, "provider" | "repository_url"> & {
  provider?: Exclude<RepositoryUpdateContractInput["provider"], null>;
  repository_url?: Exclude<RepositoryUpdateContractInput["repository_url"], null>;
};

export const repositoriesApi = (client: ApiClient) => ({
  list: (projectId: string) =>
    client.GET("/api/v1/projects/{project_id}/repositories", {
      params: { path: { project_id: projectId } },
    }),

  get: (repositoryId: string) =>
    client.GET("/api/v1/repositories/{repository_id}", {
      params: { path: { repository_id: repositoryId } },
    }),

  create: (projectId: string, body: RepositoryCreateInput) =>
    client.POST("/api/v1/projects/{project_id}/repositories", {
      params: { path: { project_id: projectId } },
      body,
    }),

  update: (repositoryId: string, body: RepositoryUpdateInput) =>
    client.PATCH("/api/v1/repositories/{repository_id}", {
      params: { path: { repository_id: repositoryId } },
      body,
    }),

  delete: (repositoryId: string) =>
    client.DELETE("/api/v1/repositories/{repository_id}", {
      params: { path: { repository_id: repositoryId } },
    }),
});

