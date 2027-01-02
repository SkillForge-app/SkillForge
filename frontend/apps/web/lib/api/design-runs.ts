import type { ApiClient } from "./client";
import type { components, paths } from "./schema";

type DesignRunCreateInput =
  paths["/api/v1/design-runs"]["post"]["requestBody"]["content"]["application/json"];
type DesignRunAnswersInput =
  paths["/api/v1/design-runs/{run_id}/answers"]["post"]["requestBody"]["content"]["application/json"];

export type DesignRun = components["schemas"]["DesignRunResponse"];

export const designRunsApi = (client: ApiClient) => ({
  create: (body: DesignRunCreateInput) => client.POST("/api/v1/design-runs", { body }),

  get: (runId: string, init?: Pick<RequestInit, "signal">) =>
    client.GET("/api/v1/design-runs/{run_id}", {
      params: { path: { run_id: runId } },
      ...init,
    }),

  /** Every design run of a project, newest first. */
  listForProject: (projectId: string, init?: Pick<RequestInit, "signal">) =>
    client.GET("/api/v1/projects/{project_id}/design-runs", {
      params: { path: { project_id: projectId } },
      ...init,
    }),

  answer: (runId: string, body: DesignRunAnswersInput) =>
    client.POST("/api/v1/design-runs/{run_id}/answers", {
      params: { path: { run_id: runId } },
      body,
    }),
});
