"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowLeft,
  Check,
  CircleAlert,
  Code2,
  FilePlus2,
  Layers3,
  LoaderCircle,
  RefreshCw,
  Sparkles,
  WandSparkles,
} from "lucide-react";
import AutoDir from "@/components/auto-dir";
import LanguageToggle from "@/components/language-toggle";
import SafetyBlockPanel from "@/components/safety-block-panel";
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { designRunsApi, type GapDecision, type GapMatch } from "@/lib/api/design-runs";
import {
  classifyApiError,
  classifyThrown,
  describeApiError,
  errorLine,
  isBlock,
  type ApiErrorInfo,
  type ErrorContext,
} from "@/lib/api/errors";
import { generateNewSkill, resolveGapCheck, type GapOutcome } from "@/lib/gap-check";
import { useI18n } from "@/lib/i18n/client";
import { intlLocale } from "@/lib/i18n/config";
import { platformLabel } from "@/lib/platforms";

const api = designRunsApi(createApiClient());

// Limits of SkillSpec `skill.title` and `skill.summary` (lib/skillspec/schema.json).
const titleMax = 80;
const summaryMax = 300;

type Phase =
  | { kind: "loading" }
  | { kind: "continuing" }
  | { kind: "candidates"; candidates: GapMatch[] }
  | { kind: "error"; info: ApiErrorInfo; context: ErrorContext };

type Busy = { action: GapDecision["action"]; versionId?: string } | null;
// Failures are kept as what failed, not as text, so their message follows a language switch.
// `panel` marks a decision the safety check blocked: it shows the safety panel, not a line.
type Failure = { info: ApiErrorInfo; context: ErrorContext; panel: boolean };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function stringOf(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

/** What a match says about itself: the gap card first, then the pinned version's spec. */
function readMatch(match: GapMatch) {
  const card = match.skill;
  const spec = isRecord(match.spec) ? match.spec : null;
  const meta = spec && isRecord(spec.skill) ? spec.skill : {};
  const targets =
    spec && Array.isArray(spec.targets)
      ? spec.targets.filter((target): target is string => typeof target === "string")
      : [];
  return {
    title: stringOf(card.title) ?? stringOf(meta.title),
    summary: stringOf(card.description) ?? stringOf(meta.summary),
    domain: stringOf(card.domain) ?? stringOf(meta.domain),
    // SkillSpec names Claude Code "claude"; the label table knows it as claude_code.
    platforms: targets.map((target) => platformLabel(target === "claude" ? "claude_code" : target)),
    spec,
    meta,
  };
}

export default function MatchPage({ requestId }: { requestId: string }) {
  const router = useRouter();
  const { locale, t, plural } = useI18n();
  const percentFormat = new Intl.NumberFormat(intlLocale[locale], {
    style: "percent",
    maximumFractionDigits: 0,
  });
  const [phase, setPhase] = useState<Phase>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState<Busy>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState({ title: "", summary: "" });
  const [draftInvalid, setDraftInvalid] = useState(false);

  const progressPath = `/skills/jobs/${encodeURIComponent(requestId)}`;

  useEffect(() => {
    const controller = new AbortController();

    function signOut() {
      clearAccessToken();
      router.replace("/auth/sign-in");
    }

    function follow(outcome: GapOutcome) {
      if (outcome.kind === "unauthorized") return signOut();
      if (outcome.kind === "candidates")
        return setPhase({ kind: "candidates", candidates: outcome.candidates });
      if (outcome.kind === "generated") {
        setPhase({ kind: "continuing" });
        return router.replace(progressPath);
      }
      setPhase({ kind: "error", info: outcome.info, context: outcome.context });
    }

    async function load() {
      if (!getAccessToken()) return signOut();
      try {
        const runResult = await api.get(requestId, { signal: controller.signal });
        if (runResult.response.status === 401) return signOut();
        if (!runResult.response.ok || runResult.error || !runResult.data) {
          const info = classifyApiError(runResult.response, runResult.error, "load_status");
          return setPhase({ kind: "error", info, context: "load_status" });
        }
        // Only a run waiting for this decision has a match step; any other follows its job page.
        if (runResult.data.status !== "awaiting_decision") return router.replace(progressPath);
        follow(await resolveGapCheck(api, requestId, controller.signal));
      } catch (caught) {
        if (caught instanceof DOMException && caught.name === "AbortError") return;
        setPhase({
          kind: "error",
          info: classifyThrown(caught, "load_gap_check"),
          context: "load_gap_check",
        });
      }
    }

    void load();
    return () => controller.abort();
  }, [attempt, progressPath, requestId, router]);

  async function decide(body: GapDecision, next: string) {
    if (busy) return;
    setBusy({ action: body.action, versionId: body.version_id ?? undefined });
    setFailure(null);
    try {
      const { data, error, response } = await api.decide(requestId, body);
      if (response.status === 401) {
        clearAccessToken();
        router.replace("/auth/sign-in");
        return;
      }
      if (!response.ok || error || !data) {
        const info = classifyApiError(response, error, "decision");
        setFailure({ info, context: "decision", panel: isBlock(info) });
        return;
      }
      router.push(next);
    } catch (caught) {
      setFailure({ info: classifyThrown(caught, "decision"), context: "decision", panel: false });
    } finally {
      setBusy(null);
    }
  }

  async function createNew() {
    if (busy) return;
    setBusy({ action: "generate" });
    setFailure(null);
    const outcome = await generateNewSkill(api, requestId);
    setBusy(null);
    if (outcome.kind === "unauthorized") {
      clearAccessToken();
      router.replace("/auth/sign-in");
    } else if (outcome.kind === "error") {
      setFailure({ info: outcome.info, context: outcome.context, panel: false });
    } else {
      router.push(progressPath);
    }
  }

  function startCustomizing(match: GapMatch) {
    const { title, summary } = readMatch(match);
    setEditing(match.version_id);
    setDraft({ title: title ?? "", summary: summary ?? "" });
    setDraftInvalid(false);
    setFailure(null);
  }

  function submitCustomized(event: FormEvent<HTMLFormElement>, match: GapMatch) {
    event.preventDefault();
    const { spec, meta } = readMatch(match);
    const title = draft.title.trim();
    const summary = draft.summary.trim();
    if (!title || !summary || !spec) {
      setDraftInvalid(true);
      return;
    }
    void decide(
      {
        action: "customize",
        skill_id: match.skill_id,
        version_id: match.version_id,
        spec: { ...spec, skill: { ...meta, title, summary } },
      },
      // The customized spec becomes the run's spec version: the result page packages it.
      `${progressPath}/result`,
    );
  }

  const candidates = phase.kind === "candidates" ? phase.candidates : [];
  const failureLine = failure ? errorLine(failure.info, failure.context, { locale }) : "";

  return (
    <main className="match-page">
      <header className="match-topbar">
        <Link className="match-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="match-brand-mark">
            <Sparkles size={18} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="topbar-actions">
          <LanguageToggle />
          <Link className="match-exit" href={progressPath}>
            <ArrowLeft size={17} className="flip-rtl" />
            <span>{t("match.exit")}</span>
          </Link>
        </div>
      </header>

      <section className="match-main" aria-labelledby="match-title">
        <div className="match-eyebrow">
          <Layers3 size={15} /> {t("match.eyebrow")}
        </div>

        {phase.kind === "loading" || phase.kind === "continuing" ? (
          <>
            <h1 id="match-title">{t("match.title")}</h1>
            <div className="match-loading" role="status" aria-live="polite">
              <LoaderCircle size={18} className="job-progress-spinner" />{" "}
              {phase.kind === "loading" ? t("match.loading") : t("match.continuing")}
            </div>
          </>
        ) : phase.kind === "error" ? (
          <>
            <h1 id="match-title">{t("match.errorTitle")}</h1>
            <section className="match-empty-card" role="alert">
              <span className="match-empty-icon match-error-icon">
                <CircleAlert size={22} />
              </span>
              <p>{errorLine(phase.info, phase.context, { locale })}</p>
              {failure && !failure.panel ? <p>{failureLine}</p> : null}
              <div className="match-empty-actions">
                <button
                  className="match-secondary-action"
                  type="button"
                  onClick={() => {
                    setPhase({ kind: "loading" });
                    setFailure(null);
                    setAttempt((value) => value + 1);
                  }}
                >
                  <RefreshCw size={16} /> {t("match.retry")}
                </button>
                <button
                  className="match-primary-action"
                  type="button"
                  disabled={busy !== null}
                  aria-busy={busy?.action === "generate"}
                  onClick={() => void createNew()}
                >
                  <WandSparkles size={16} />{" "}
                  {busy?.action === "generate" ? t("match.creating") : t("match.createNew")}
                </button>
              </div>
            </section>
          </>
        ) : (
          <>
            <h1 id="match-title">{t("match.title")}</h1>
            <p className="match-intro">{t("match.intro")}</p>
            <section className="match-results" aria-live="polite">
              <div className="match-results-heading">
                <h2>{plural("match.results", candidates.length)}</h2>
                <p>{plural("match.resultsHint", candidates.length)}</p>
              </div>
              <div className="match-skill-list">
                {candidates.map((match) => {
                  const skill = readMatch(match);
                  const usingThis =
                    busy?.action === "use_existing" && busy.versionId === match.version_id;
                  const savingThis =
                    busy?.action === "customize" && busy.versionId === match.version_id;
                  return (
                    <article className="match-skill-card" key={match.version_id}>
                      <div className="match-skill-icon">
                        <Code2 size={20} />
                      </div>
                      <div className="match-skill-content">
                        <div className="match-skill-title-row">
                          {skill.title ? (
                            <AutoDir as="h3">{skill.title}</AutoDir>
                          ) : (
                            <h3>{t("match.untitled")}</h3>
                          )}
                          {match.version_number ? (
                            <span className="match-version" dir="ltr">
                              {t("match.version", { number: match.version_number })}
                            </span>
                          ) : null}
                        </div>
                        {skill.summary ? (
                          <AutoDir as="p">{skill.summary}</AutoDir>
                        ) : (
                          <p>{t("match.noDescription")}</p>
                        )}
                        <div className="match-skill-meta">
                          <span>
                            {t("match.similarity", { percent: percentFormat.format(match.score) })}
                          </span>
                          {skill.platforms.map((platform) => (
                            <span key={platform}>{platform}</span>
                          ))}
                          {skill.domain ? (
                            <AutoDir className="match-tag">{skill.domain}</AutoDir>
                          ) : null}
                        </div>
                        {editing === match.version_id ? (
                          <form
                            className="match-customize"
                            onSubmit={(event) => submitCustomized(event, match)}
                            noValidate
                            aria-label={t("match.customizeTitle")}
                          >
                            <p>{t("match.customizeHint")}</p>
                            <label>
                              <span>{t("match.nameLabel")}</span>
                              <input
                                className="question-textarea"
                                dir="auto"
                                value={draft.title}
                                maxLength={titleMax}
                                required
                                aria-invalid={draftInvalid && !draft.title.trim()}
                                onChange={(event) =>
                                  setDraft((current) => ({ ...current, title: event.target.value }))
                                }
                              />
                            </label>
                            <label>
                              <span>{t("match.summaryLabel")}</span>
                              <textarea
                                className="question-textarea"
                                dir="auto"
                                value={draft.summary}
                                maxLength={summaryMax}
                                rows={3}
                                required
                                aria-invalid={draftInvalid && !draft.summary.trim()}
                                onChange={(event) =>
                                  setDraft((current) => ({
                                    ...current,
                                    summary: event.target.value,
                                  }))
                                }
                              />
                            </label>
                            {draftInvalid ? (
                              <p className="match-preview-notice" role="alert">
                                {t("match.required")}
                              </p>
                            ) : null}
                            <div className="match-card-actions">
                              <button
                                className="match-primary-action"
                                type="submit"
                                disabled={busy !== null}
                                aria-busy={savingThis}
                              >
                                <Check size={16} />{" "}
                                {savingThis ? t("match.saving") : t("match.saveCustomized")}
                              </button>
                              <button
                                className="match-secondary-action"
                                type="button"
                                disabled={busy !== null}
                                onClick={() => setEditing(null)}
                              >
                                {t("match.cancel")}
                              </button>
                            </div>
                          </form>
                        ) : (
                          <div className="match-card-actions">
                            <button
                              className="match-primary-action"
                              type="button"
                              disabled={busy !== null}
                              aria-busy={usingThis}
                              onClick={() =>
                                void decide(
                                  {
                                    action: "use_existing",
                                    skill_id: match.skill_id,
                                    version_id: match.version_id,
                                  },
                                  `/library/${encodeURIComponent(match.skill_id)}`,
                                )
                              }
                            >
                              <Check size={16} /> {usingThis ? t("match.using") : t("match.use")}
                            </button>
                            {skill.spec ? (
                              <button
                                className="match-secondary-action"
                                type="button"
                                disabled={busy !== null}
                                onClick={() => startCustomizing(match)}
                              >
                                <FilePlus2 size={16} /> {t("match.customize")}
                              </button>
                            ) : null}
                          </div>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
              <div className="match-new-skill">
                <div>
                  <strong>{t("match.newTitle")}</strong>
                  <p>{t("match.newHint")}</p>
                </div>
                <button
                  className="match-secondary-action"
                  type="button"
                  disabled={busy !== null}
                  aria-busy={busy?.action === "generate"}
                  onClick={() => void createNew()}
                >
                  <WandSparkles size={16} />{" "}
                  {busy?.action === "generate" ? t("match.creating") : t("match.createNew")}
                </button>
              </div>
            </section>
            {failure?.panel ? (
              <SafetyBlockPanel
                text={describeApiError(failure.info, failure.context, { locale })}
              />
            ) : failure ? (
              <p className="match-preview-notice" role="alert">
                {failureLine}
              </p>
            ) : null}
          </>
        )}

        <p className="match-request-id">
          {t("match.requestId")} <span dir="ltr">{requestId}</span>
        </p>
      </section>
    </main>
  );
}
