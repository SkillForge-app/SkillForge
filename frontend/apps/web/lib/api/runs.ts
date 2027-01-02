import type { ApiClient } from "./client";
import { downloadZip } from "./download";
import type { components, paths } from "./schema";

export type CompilationRunCreateInput =
  paths["/api/v1/runs"]["post"]["requestBody"]["content"]["application/json"];
export type CompilationRun = components["schemas"]["RunResponse"];
export type PackagePreview = components["schemas"]["PackagePreviewResponse"];
export type InstallationGuide = components["schemas"]["InstallationResponse"];

export const runsApi = (client: ApiClient) => ({
  create: (body: CompilationRunCreateInput, signal?: AbortSignal) =>
    client.POST("/api/v1/runs", { body, signal }),

  get: (runId: string, signal?: AbortSignal) =>
    client.GET("/api/v1/runs/{run_id}", {
      params: { path: { run_id: runId } },
      signal,
    }),

  preview: (runId: string, signal?: AbortSignal) =>
    client.GET("/api/v1/runs/{run_id}/files", {
      params: { path: { run_id: runId } },
      signal,
    }),

  installation: (runId: string, signal?: AbortSignal) =>
    client.GET("/api/v1/runs/{run_id}/installation", {
      params: { path: { run_id: runId } },
      signal,
    }),
});

export async function downloadRunZip(runId: string) {
  await downloadZip(
    `/api/v1/runs/${encodeURIComponent(runId)}/download`,
    `skill-${runId}.zip`,
    "Package download failed",
  );
}
