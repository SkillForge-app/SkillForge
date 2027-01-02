// The user's wizard work: their newest projects, each with its latest design run. One request for
// the projects and one per project, so it is capped until Backend can return both together.
import { createApiClient } from "@/lib/api/client";
import { designRunsApi, type DesignRun } from "@/lib/api/design-runs";
import { ApiRequestError } from "@/lib/api/errors";
import { projectsApi } from "@/lib/api/projects";

export const maxProjects = 20;

const client = createApiClient();
const projects = projectsApi(client);
const designRuns = designRunsApi(client);

export type WizardItem = {
  projectId: string;
  name: string;
  run: DesignRun;
};

export type WizardWork = {
  /** Projects that have a design run, newest run first. */
  items: WizardItem[];
  /** Projects whose design runs could not be loaded. */
  failed: number;
  /** True when the user has more projects than were looked at. */
  capped: boolean;
};

type FailedCall = { response: Response; error?: unknown };

function requestError({ response, error }: FailedCall) {
  return new ApiRequestError(
    `Request failed (${response.status})`,
    response.status,
    error,
    response.headers?.get("Retry-After") ?? null,
  );
}

/** Throws ApiRequestError (or fetch's TypeError) when nothing can be shown, and on any 401. */
export async function loadWizardWork(signal: AbortSignal): Promise<WizardWork> {
  const listed = await projects.list({ signal });
  if (!listed.response.ok || listed.error || !listed.data) throw requestError(listed);

  const newest = [...listed.data]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, maxProjects);

  const latest = await Promise.all(
    newest.map(async (project) => {
      try {
        const runs = await designRuns.listForProject(project.id, { signal });
        if (!runs.response.ok || runs.error || !runs.data) return { failure: requestError(runs) };
        const [run] = runs.data; // Backend returns the newest first.
        return { item: run ? { projectId: project.id, name: project.name, run } : null };
      } catch (failure) {
        return { failure };
      }
    }),
  );
  signal.throwIfAborted();

  const items: WizardItem[] = [];
  const failures: unknown[] = [];
  for (const result of latest) {
    if ("failure" in result) {
      const status = result.failure instanceof ApiRequestError ? result.failure.status : null;
      if (status === 401) throw result.failure;
      // 404: the project was deleted after it was listed.
      if (status !== 404) failures.push(result.failure);
    } else if (result.item) {
      items.push(result.item);
    }
  }
  if (failures.length && !items.length) throw failures[0];

  items.sort((a, b) => b.run.created_at.localeCompare(a.run.created_at));
  return { items, failed: failures.length, capped: listed.data.length > maxProjects };
}
