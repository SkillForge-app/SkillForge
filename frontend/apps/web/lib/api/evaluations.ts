import type { ApiClient } from "./client";
import type { components, paths } from "./schema";

type EvaluationCreateInput =
  paths["/api/v1/evaluations"]["post"]["requestBody"]["content"]["application/json"];
type EvaluationListQuery = NonNullable<paths["/api/v1/evaluations"]["get"]["parameters"]["query"]>;
type EvaluationTaskListQuery = NonNullable<
  paths["/api/v1/evaluations/tasks"]["get"]["parameters"]["query"]
>;

export type EvaluationModelsAnswered = Partial<
  Record<"answer" | "judge", Record<string, number>>
>;
export type EvaluationSpend = components["schemas"]["EvaluationSpend"];
export type EvaluationReport = Omit<
  components["schemas"]["EvaluationReport"],
  "models_answered"
> & {
  models_answered?: EvaluationModelsAnswered | null;
};
export type EvaluationRun = Omit<
  components["schemas"]["EvaluationRunResponse"],
  "report_data"
> & {
  report_data: EvaluationReport | null;
};
export type EvaluationTask = components["schemas"]["EvaluationTaskResponse"];

export const evaluationsApi = (client: ApiClient) => ({
  list: (query?: EvaluationListQuery) => client.GET("/api/v1/evaluations", { params: { query } }),

  listTasks: (query?: EvaluationTaskListQuery) =>
    client.GET("/api/v1/evaluations/tasks", { params: { query } }),

  create: (body: EvaluationCreateInput) => client.POST("/api/v1/evaluations", { body }),

  get: (runId: string, init?: Pick<RequestInit, "signal">) =>
    client.GET("/api/v1/evaluations/{run_id}", {
      params: { path: { run_id: runId } },
      ...init,
    }),
});

