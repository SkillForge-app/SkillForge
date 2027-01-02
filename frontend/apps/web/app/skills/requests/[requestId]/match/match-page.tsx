"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowRight,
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
import SafetyBlockPanel from "@/components/safety-block-panel";
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { designRunsApi, type GapDecision, type GapMatch } from "@/lib/api/design-runs";
import {
  classifyApiError,
  classifyThrown,
  describeApiError,
  errorLine,
  isBlock,
  type ErrorText,
} from "@/lib/api/errors";
import { generateNewSkill, resolveGapCheck, type GapOutcome } from "@/lib/gap-check";
import { platformLabel } from "@/lib/platforms";

const api = designRunsApi(createApiClient());

// Limits of SkillSpec `skill.title` and `skill.summary` (lib/skillspec/schema.json).
const titleMax = 80;
const summaryMax = 300;

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  exit: "الرجوع لحالة الطلب",
  eyebrow: "مهارات من المكتبة",
  title: "في مهارة في المكتبة ممكن تناسب طلبك",
  intro: "استخدم مهارة منشورة زي ما هي، أو خصّص اسمها ووصفها، أو كمّل بإنشاء مهارة جديدة من وصفك.",
  loading: "بندوّر في المكتبة على مهارة مشابهة…",
  continuing: "مفيش مهارة قريبة كفاية، فهنكمّل بإنشاء مهارة جديدة…",
  resultsOne: "لقينا مهارة ممكن تناسبك",
  resultsMany: "لقينا كذا مهارة ممكن تناسبك",
  resultsHintOne: "راجع وصف المهارة قبل ما تختار.",
  resultsHintMany: "اختار المهارة الأقرب لاحتياجك.",
  untitled: "مهارة من المكتبة",
  noDescription: "مفيش وصف للمهارة دي.",
  version: (number: number) => `v${number}`,
  similarity: (percent: string) => `تشابه ${percent}`,
  use: "استخدم المهارة دي",
  using: "بنجهّز المهارة…",
  customize: "خصّصها",
  customizeTitle: "خصّص المهارة",
  customizeHint: "غيّر الاسم والوصف. باقي المهارة زي ما هو في المكتبة.",
  nameLabel: "الاسم",
  summaryLabel: "الوصف",
  required: "الاسم والوصف مطلوبين.",
  saveCustomized: "احفظ واستخدم النسخة دي",
  saving: "بنحفظ نسختك…",
  cancel: "إلغاء",
  newTitle: "عايز تبدأ من الصفر؟",
  newHint: "كمّل بإنشاء مهارة جديدة من وصفك.",
  createNew: "إنشاء مهارة جديدة",
  creating: "بنبدأ إنشاء المهارة…",
  errorTitle: "حصلت مشكلة",
  retry: "حاول تاني",
  requestId: "معرّف الطلب:",
};

type Phase =
  | { kind: "loading" }
  | { kind: "continuing" }
  | { kind: "candidates"; candidates: GapMatch[] }
  | { kind: "error"; message: string };

type Busy = { action: GapDecision["action"]; versionId?: string } | null;
type Failure = { block: true; text: ErrorText } | { block: false; message: string };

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

const percentFormat = new Intl.NumberFormat("ar-EG", {
  style: "percent",
  maximumFractionDigits: 0,
});

export default function MatchPage({ requestId }: { requestId: string }) {
  const router = useRouter();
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
      setPhase({ kind: "error", message: errorLine(outcome.info, outcome.context) });
    }

    async function load() {
      if (!getAccessToken()) return signOut();
      try {
        const runResult = await api.get(requestId, { signal: controller.signal });
        if (runResult.response.status === 401) return signOut();
        if (!runResult.response.ok || runResult.error || !runResult.data) {
          const info = classifyApiError(runResult.response, runResult.error, "load_status");
          return setPhase({ kind: "error", message: errorLine(info, "load_status") });
        }
        // Only a run waiting for this decision has a match step; any other follows its job page.
        if (runResult.data.status !== "awaiting_decision") return router.replace(progressPath);
        follow(await resolveGapCheck(api, requestId, controller.signal));
      } catch (caught) {
        if (caught instanceof DOMException && caught.name === "AbortError") return;
        setPhase({
          kind: "error",
          message: errorLine(classifyThrown(caught, "load_gap_check"), "load_gap_check"),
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
        setFailure(
          isBlock(info)
            ? { block: true, text: describeApiError(info, "decision") }
            : { block: false, message: errorLine(info, "decision") },
        );
        return;
      }
      router.push(next);
    } catch (caught) {
      setFailure({
        block: false,
        message: errorLine(classifyThrown(caught, "decision"), "decision"),
      });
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
      setFailure({ block: false, message: errorLine(outcome.info, outcome.context) });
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
  const many = candidates.length > 1;

  return (
    <main className="match-page" dir="rtl">
      <header className="match-topbar">
        <Link className="match-brand" href="/" aria-label={text.home}>
          <span className="match-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="match-exit" href={progressPath}>
          <ArrowRight size={17} />
          <span>{text.exit}</span>
        </Link>
      </header>

      <section className="match-main" aria-labelledby="match-title">
        <div className="match-eyebrow">
          <Layers3 size={15} /> {text.eyebrow}
        </div>

        {phase.kind === "loading" || phase.kind === "continuing" ? (
          <>
            <h1 id="match-title">{text.title}</h1>
            <div className="match-loading" role="status" aria-live="polite">
              <LoaderCircle size={18} className="job-progress-spinner" />{" "}
              {phase.kind === "loading" ? text.loading : text.continuing}
            </div>
          </>
        ) : phase.kind === "error" ? (
          <>
            <h1 id="match-title">{text.errorTitle}</h1>
            <section className="match-empty-card" role="alert">
              <span className="match-empty-icon match-error-icon">
                <CircleAlert size={22} />
              </span>
              <p>{phase.message}</p>
              {failure && !failure.block ? <p>{failure.message}</p> : null}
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
                  <RefreshCw size={16} /> {text.retry}
                </button>
                <button
                  className="match-primary-action"
                  type="button"
                  disabled={busy !== null}
                  aria-busy={busy?.action === "generate"}
                  onClick={() => void createNew()}
                >
                  <WandSparkles size={16} />{" "}
                  {busy?.action === "generate" ? text.creating : text.createNew}
                </button>
              </div>
            </section>
          </>
        ) : (
          <>
            <h1 id="match-title">{text.title}</h1>
            <p className="match-intro">{text.intro}</p>
            <section className="match-results" aria-live="polite">
              <div className="match-results-heading">
                <h2>{many ? text.resultsMany : text.resultsOne}</h2>
                <p>{many ? text.resultsHintMany : text.resultsHintOne}</p>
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
                            <h3>{text.untitled}</h3>
                          )}
                          {match.version_number ? (
                            <span className="match-version" dir="ltr">
                              {text.version(match.version_number)}
                            </span>
                          ) : null}
                        </div>
                        {skill.summary ? (
                          <AutoDir as="p">{skill.summary}</AutoDir>
                        ) : (
                          <p>{text.noDescription}</p>
                        )}
                        <div className="match-skill-meta">
                          <span>{text.similarity(percentFormat.format(match.score))}</span>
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
                            aria-label={text.customizeTitle}
                          >
                            <p>{text.customizeHint}</p>
                            <label>
                              <span>{text.nameLabel}</span>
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
                              <span>{text.summaryLabel}</span>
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
                                {text.required}
                              </p>
                            ) : null}
                            <div className="match-card-actions">
                              <button
                                className="match-primary-action"
                                type="submit"
                                disabled={busy !== null}
                                aria-busy={savingThis}
                              >
                                <Check size={16} /> {savingThis ? text.saving : text.saveCustomized}
                              </button>
                              <button
                                className="match-secondary-action"
                                type="button"
                                disabled={busy !== null}
                                onClick={() => setEditing(null)}
                              >
                                {text.cancel}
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
                              <Check size={16} /> {usingThis ? text.using : text.use}
                            </button>
                            {skill.spec ? (
                              <button
                                className="match-secondary-action"
                                type="button"
                                disabled={busy !== null}
                                onClick={() => startCustomizing(match)}
                              >
                                <FilePlus2 size={16} /> {text.customize}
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
                  <strong>{text.newTitle}</strong>
                  <p>{text.newHint}</p>
                </div>
                <button
                  className="match-secondary-action"
                  type="button"
                  disabled={busy !== null}
                  aria-busy={busy?.action === "generate"}
                  onClick={() => void createNew()}
                >
                  <WandSparkles size={16} />{" "}
                  {busy?.action === "generate" ? text.creating : text.createNew}
                </button>
              </div>
            </section>
            {failure?.block ? (
              <SafetyBlockPanel text={failure.text} />
            ) : failure ? (
              <p className="match-preview-notice" role="alert">
                {failure.message}
              </p>
            ) : null}
          </>
        )}

        <p className="match-request-id">
          {text.requestId} <span dir="ltr">{requestId}</span>
        </p>
      </section>
    </main>
  );
}
