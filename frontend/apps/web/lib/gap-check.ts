// P0-6: the library match step of a design run.
//
// A run created with gap_check_enabled stops in `awaiting_decision` after analysis (and after the
// clarifying answers). The match page is shown only when the library has real candidates. In
// every other case the run continues as a new skill with no click and no "not available" screen:
//   - GET gap-check says verdict "new" (no match close enough), empty registry included;
//   - 503: the gap check is unavailable (always so in fake mode, or when embeddings fail);
//   - 409: not ready, not enabled, or stale (a matched skill was taken down since).
import type { designRunsApi, DesignRun, GapCheck, GapMatch } from "@/lib/api/design-runs";
import { classifyApiError, classifyThrown, type ApiErrorInfo } from "@/lib/api/errors";

type DesignRunsApi = ReturnType<typeof designRunsApi>;

export type GapOutcome =
  /** Real candidates: show the match page. */
  | { kind: "candidates"; result: GapCheck; candidates: GapMatch[] }
  /** The "generate" decision was posted. `run` is null when the run was already decided (409). */
  | { kind: "generated"; run: DesignRun | null }
  | { kind: "unauthorized" }
  | { kind: "error"; info: ApiErrorInfo; context: "load_gap_check" | "decision" };

/**
 * The matches worth offering: only when the verdict says the library has one ("exists" or
 * "similar"), and only those at least as close as the "similar" threshold. The gap check always
 * returns its top k, so a "new" verdict can still carry weak matches: those are not candidates.
 */
export function realCandidates(result: GapCheck): GapMatch[] {
  if (result.verdict === "new") return [];
  return result.matches.filter((match) => match.score >= result.similar_threshold);
}

function isAbort(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError";
}

/** Post the "generate" decision: continue the run as a new skill. */
export async function generateNewSkill(api: DesignRunsApi, runId: string): Promise<GapOutcome> {
  try {
    const { data, error, response } = await api.decide(runId, { action: "generate" });
    if (response.status === 401) return { kind: "unauthorized" };
    // Already decided (another tab, or a repeated effect): the run has moved on, so just follow it.
    if (response.status === 409) return { kind: "generated", run: null };
    if (!response.ok || error || !data)
      return {
        kind: "error",
        info: classifyApiError(response, error, "decision"),
        context: "decision",
      };
    return { kind: "generated", run: data };
  } catch (caught) {
    return { kind: "error", info: classifyThrown(caught, "decision"), context: "decision" };
  }
}

/**
 * Load the gap check of a run in `awaiting_decision`. With real candidates, return them; with
 * none, or when the check is unavailable (503) or unusable (409), post "generate" at once.
 * An AbortError from `signal` is rethrown.
 */
export async function resolveGapCheck(
  api: DesignRunsApi,
  runId: string,
  signal?: AbortSignal,
): Promise<GapOutcome> {
  let reason: string;
  try {
    const { data, error, response } = await api.gapCheck(runId, { signal });
    if (response.status === 401) return { kind: "unauthorized" };
    if (response.ok && data && !error) {
      const candidates = realCandidates(data);
      if (candidates.length) return { kind: "candidates", result: data, candidates };
      reason = `verdict "${data.verdict}", ${data.matches.length} match(es) returned, none close enough`;
    } else if (response.status === 503) {
      reason = "gap check unavailable (503)";
    } else if (response.status === 409) {
      reason = "gap check not ready, not enabled or stale (409)";
    } else {
      return {
        kind: "error",
        info: classifyApiError(response, error, "load_gap_check"),
        context: "load_gap_check",
      };
    }
  } catch (caught) {
    if (isAbort(caught)) throw caught;
    return {
      kind: "error",
      info: classifyThrown(caught, "load_gap_check"),
      context: "load_gap_check",
    };
  }
  // The page went away meanwhile: do not decide for it. A repeat of this call decides instead.
  if (signal?.aborted) throw new DOMException("The gap check was aborted", "AbortError");
  console.info(`[gap-check] ${reason}: continuing with a new skill`);
  return generateNewSkill(api, runId);
}
