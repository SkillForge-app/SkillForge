import type { ApiClient } from "./client";
import type { components, paths } from "./schema";

type DesignRunCreateInput =
  paths["/api/v1/design-runs"]["post"]["requestBody"]["content"]["application/json"];
type DesignRunAnswersInput =
  paths["/api/v1/design-runs/{run_id}/answers"]["post"]["requestBody"]["content"]["application/json"];

export type DesignRun = components["schemas"]["DesignRunResponse"];
export type GapCheck = components["schemas"]["GapCheckResponse"];
export type GapMatch = components["schemas"]["GapMatchResponse"];
export type GapDecision = components["schemas"]["GapDecisionRequest"];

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

  /** The library matches of a run in `awaiting_decision` (409 not ready or stale, 503 unavailable). */
  gapCheck: (runId: string, init?: Pick<RequestInit, "signal">) =>
    client.GET("/api/v1/design-runs/{run_id}/gap-check", {
      params: { path: { run_id: runId } },
      ...init,
    }),

  /** Reuse a match, customize it, or generate a new skill (409 when already decided). */
  decide: (runId: string, body: GapDecision) =>
    client.POST("/api/v1/design-runs/{run_id}/decision", {
      params: { path: { run_id: runId } },
      body,
    }),
});
