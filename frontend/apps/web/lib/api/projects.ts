import type { ApiClient } from "./client";
import type { paths } from "./schema";

type ProjectCreateInput =
  paths["/api/v1/projects"]["post"]["requestBody"]["content"]["application/json"];
type ProjectUpdateContractInput =
  paths["/api/v1/projects/{project_id}"]["patch"]["requestBody"]["content"]["application/json"];
// Backend confirms `name: null` is rejected even though this OpenAPI snapshot marks it nullable.
type ProjectUpdateInput = Omit<ProjectUpdateContractInput, "name"> & {
  name?: Exclude<ProjectUpdateContractInput["name"], null>;
};

export const projectsApi = (client: ApiClient) => ({
  list: (init?: Pick<RequestInit, "signal">) => client.GET("/api/v1/projects", { ...init }),

  get: (projectId: string) =>
    client.GET("/api/v1/projects/{project_id}", {
      params: { path: { project_id: projectId } },
    }),

  create: (body: ProjectCreateInput) => client.POST("/api/v1/projects", { body }),

  update: (projectId: string, body: ProjectUpdateInput) =>
    client.PATCH("/api/v1/projects/{project_id}", {
      params: { path: { project_id: projectId } },
      body,
    }),

  delete: (projectId: string) =>
    client.DELETE("/api/v1/projects/{project_id}", {
      params: { path: { project_id: projectId } },
    }),
});
