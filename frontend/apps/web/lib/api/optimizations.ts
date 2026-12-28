import type { ApiClient } from "./client";
import type { components, paths } from "./schema";

type OptimizationCreateInput =
  paths["/api/v1/optimizations"]["post"]["requestBody"]["content"]["application/json"];
type OptimizationListQuery = NonNullable<
  paths["/api/v1/optimizations"]["get"]["parameters"]["query"]
>;

export type OptimizationRun = components["schemas"]["OptimizationRunResponse"];
export type OptimizationResult = components["schemas"]["OptimizationResult"];
export type OptimizationCandidate = components["schemas"]["OptimizationCandidate"];
export type RejectedOptimizationCandidate =
  components["schemas"]["RejectedOptimizationCandidate"];
export type OptimizationCandidateResult = OptimizationResult["candidates"][number];
export type OptimizationComparison = components["schemas"]["OptimizationComparison"];
export type OptimizationReason =
  components["schemas"]["CandidateComparisonSummary"]["reasons"][number];
export type CalibrationLabelsReason = components["schemas"]["CalibrationLabelsReason"];
export type CandidateSafety = components["schemas"]["CandidateSafety"];
export type CandidateComparisonSummary = components["schemas"]["CandidateComparisonSummary"];
export type CriticalItemComparison = components["schemas"]["CriticalItemComparison"];
export type OptimizationSummary = components["schemas"]["OptimizationSummary"];

export const optimizationsApi = (client: ApiClient) => ({
  list: (query?: OptimizationListQuery) =>
    client.GET("/api/v1/optimizations", { params: { query } }),

  create: (body: OptimizationCreateInput) => client.POST("/api/v1/optimizations", { body }),

  get: (runId: string, init?: Pick<RequestInit, "signal">) =>
    client.GET("/api/v1/optimizations/{run_id}", {
      params: { path: { run_id: runId } },
      ...init,
    }),
});

