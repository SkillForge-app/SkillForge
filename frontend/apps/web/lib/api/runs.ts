import type { ApiClient } from "./client";
import { getAccessToken } from "./client";
import { ApiRequestError } from "./errors";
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
  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || window.location.origin;
  const url = new URL(`/api/v1/runs/${encodeURIComponent(runId)}/download`, baseUrl);
  const token = getAccessToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(url, { method: "GET", headers });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw new ApiRequestError(
      `Package download failed (${response.status})`,
      response.status,
      body,
      response.headers.get("Retry-After"),
    );
  }

  const disposition = response.headers.get("content-disposition") ?? "";
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const plainName = disposition.match(/filename="?([^";]+)"?/i)?.[1];
  let fileName = encodedName
    ? decodeURIComponent(encodedName)
    : (plainName ?? `skill-${runId}.zip`);
  fileName = fileName.replace(/[\\/:*?"<>|\r\n]/g, "-");
  if (!fileName.toLowerCase().endsWith(".zip")) fileName += ".zip";

  const objectUrl = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = fileName;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}
