// Per-tab state of one skill request, kept in sessionStorage so a reload keeps it.
// The keys are shared by the result, review, preview and install pages; keep them here.

export const compilationRunsKey = (designRunId: string) =>
  `skillforge_compilation_runs:${designRunId}`;
export const reviewedSpecVersionKey = (designRunId: string) =>
  `skillforge_reviewed_spec_version:${designRunId}`;

const compilationRunsPrefix = compilationRunsKey("");

/** The spec version the user saved on the review page, if any. */
export function readReviewedSpecVersion(designRunId: string): string | null {
  try {
    return window.sessionStorage.getItem(reviewedSpecVersionKey(designRunId));
  } catch {
    return null;
  }
}

/**
 * Remember a reviewed spec version, and forget the packages built from the previous one, so the
 * result page compiles the new version instead of showing the old packages.
 */
export function saveReviewedSpecVersion(designRunId: string, specVersionId: string) {
  try {
    window.sessionStorage.setItem(reviewedSpecVersionKey(designRunId), specVersionId);
    window.sessionStorage.removeItem(compilationRunsKey(designRunId));
  } catch {
    // Without storage the result page falls back to the design run's own spec version.
  }
}

/** The design run whose result page built this compilation run, when this tab knows it. */
export function findDesignRunForCompilationRun(runId: string): string | null {
  try {
    const storage = window.sessionStorage;
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (!key?.startsWith(compilationRunsPrefix)) continue;
      const value: unknown = JSON.parse(storage.getItem(key) ?? "{}");
      if (value && typeof value === "object" && Object.values(value).includes(runId)) {
        return key.slice(compilationRunsPrefix.length);
      }
    }
  } catch {
    // Unknown is fine: the page links somewhere else.
  }
  return null;
}

// The home composer's text, on its way to /skills/new (P0-7). Kept in sessionStorage, never in
// the URL: a request can be long or private, and a URL lands in history, logs and Referer.
export const draftRequestKey = "skillforge_draft_request";

/** Hand the composer's text to /skills/new. False when the browser refuses storage. */
export function saveDraftRequest(text: string): boolean {
  try {
    window.sessionStorage.setItem(draftRequestKey, text);
    return true;
  } catch {
    return false;
  }
}

/** Read the composer's text once: it is removed as it is read, so a reload starts empty. */
export function takeDraftRequest(): string | null {
  try {
    const text = window.sessionStorage.getItem(draftRequestKey);
    window.sessionStorage.removeItem(draftRequestKey);
    return text;
  } catch {
    return null;
  }
}
