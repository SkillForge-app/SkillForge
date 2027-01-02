"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";
import type { FormEvent } from "react";
import {
  ArrowRight,
  BookOpenCheck,
  Boxes,
  Check,
  Code2,
  LoaderCircle,
  Sparkles,
  UserRound,
  Workflow,
} from "lucide-react";
import SafetyBlockPanel, { useFocusWhenShown } from "@/components/safety-block-panel";
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { designRunsApi } from "@/lib/api/design-runs";
import {
  classifyApiError,
  classifyThrown,
  describeApiError,
  errorLine,
  isBlock,
  type ErrorContext,
  type ErrorText,
} from "@/lib/api/errors";
import { projectsApi } from "@/lib/api/projects";
import { takeDraftRequest } from "@/lib/skill-session";

const client = createApiClient();
const projectApi = projectsApi(client);
const designRunApi = designRunsApi(client);
const designTargetsKey = (runId: string) => `skillforge_design_targets:${runId}`;

type SkillKind = "role" | "task" | "workflow";
type Platform = "claude_code" | "codex";

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  back: "العودة للرئيسية",
  stepNumber: "١",
  step: "وصف المهارة",
  title: "إيه المهارة اللي محتاجها؟",
  intro: "ابدأ بوصف النتيجة اللي عايز الوكيل يساعدك توصل لها.",
  descriptionLabel: "احكي لنا عن الدور أو المهمة",
  required: "مطلوب",
  descriptionPlaceholder:
    "مثال: عايز مساعد يراجع كود React، يكتشف المشاكل، ويشرحلي اقتراحات الإصلاح خطوة بخطوة.",
  descriptionHint: "اكتب بطريقتك، ومش لازم تستخدم مصطلحات تقنية.",
  characters: (count: number) => `${count} حرف`,
  descriptionError: "اكتب وصفًا بسيطًا للمهارة عشان نكمل.",
  kindLegend: "نوع المهارة",
  kindError: "اختار النوع الأقرب لفكرتك.",
  kinds: {
    role: { title: "دور وظيفي", detail: "زي مهندس بيانات أو كاتب محتوى" },
    task: { title: "مهمة", detail: "شغل متكرر عايز تنفذه بسهولة" },
    workflow: { title: "سير عمل", detail: "مجموعة خطوات مترابطة" },
  } satisfies Record<SkillKind, { title: string; detail: string }>,
  platformLegend: "هتستخدم المهارة فين؟",
  platformHint: "تقدر تختار منصة واحدة أو الاتنين.",
  platformError: "اختار منصة واحدة على الأقل.",
  platforms: {
    claude_code: "تتثبت كمهارة داخل Claude Code",
    codex: "تتثبت كمهارة داخل Codex",
  } satisfies Record<Platform, string>,
  reviewNote: "هتراجع المهارة قبل ما تستخدمها.",
  submitting: "بنراجع طلبك…",
  submit: "متابعة",
  targetsNotSaved: "الطلب بدأ، لكن المتصفح مش قادر يحفظ المنصات المختارة. افتح التقدم للمتابعة.",
};

const skillKinds: { id: SkillKind; icon: typeof UserRound }[] = [
  { id: "role", icon: UserRound },
  { id: "task", icon: Code2 },
  { id: "workflow", icon: Workflow },
];

type SubmitFailure = { block: true; text: ErrorText } | { block: false; message: string };

// true once React has hydrated this page; false in the server HTML.
const subscribeNever = () => () => {};
function useHydrated() {
  return useSyncExternalStore(
    subscribeNever,
    () => true,
    () => false,
  );
}

// Product names: not translated.
const platforms: { id: Platform; title: string }[] = [
  { id: "claude_code", title: "Claude Code" },
  { id: "codex", title: "Codex" },
];

export default function NewSkillPage() {
  const router = useRouter();
  const [description, setDescription] = useState("");
  const [kind, setKind] = useState<SkillKind | null>(null);
  const [selectedPlatforms, setSelectedPlatforms] = useState<Platform[]>([]);
  const [attempted, setAttempted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [failure, setFailure] = useState<SubmitFailure | null>(null);
  const [failureCount, setFailureCount] = useState(0);
  const failureRef = useFocusWhenShown<HTMLDivElement>(failure ? failureCount : 0);
  const hydrated = useHydrated();

  function showFailure(next: SubmitFailure) {
    setFailure(next);
    setFailureCount((count) => count + 1);
  }
  function clearFailure() {
    setFailure(null);
  }

  useEffect(() => {
    if (!getAccessToken()) {
      router.replace("/auth/sign-in");
      return;
    }
    // The home composer's text (P0-7): read once from sessionStorage and removed as it is read.
    // It never travels in the URL, so an old ?request= link is ignored.
    const request = takeDraftRequest();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reads the draft once, after hydration
    if (request) setDescription(request.slice(0, 3900));
  }, [router]);

  const hasDescription = description.trim().length > 0;
  const hasPlatform = selectedPlatforms.length > 0;
  const isValid = hasDescription && kind !== null && hasPlatform;

  function togglePlatform(platform: Platform) {
    clearFailure();
    setSelectedPlatforms((current) =>
      current.includes(platform)
        ? current.filter((item) => item !== platform)
        : [...current, platform],
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAttempted(true);
    clearFailure();

    if (!getAccessToken()) {
      clearAccessToken();
      router.replace("/auth/sign-in");
      return;
    }
    if (!isValid || submitting) return;

    setSubmitting(true);
    // Part of the request sent for analysis, not page text: it stays Arabic in every locale.
    const selectedKind = kind ? text.kinds[kind].title : "مهارة";
    const cleanDescription = description.trim();
    const request = `نوع المهارة: ${selectedKind}\n\n${cleanDescription}`;
    const projectName =
      `${selectedKind} — ${cleanDescription.replace(/\s+/g, " ").slice(0, 170)}`.slice(0, 255);
    let stage: ErrorContext = "create_project";
    let projectId: string | null = null;

    try {
      const projectResult = await projectApi.create({
        name: projectName,
        description: cleanDescription,
      });
      if (projectResult.response.status === 401) {
        clearAccessToken();
        router.replace("/auth/sign-in");
        return;
      }
      if (projectResult.error || !projectResult.response.ok || !projectResult.data?.id) {
        const info = classifyApiError(projectResult.response, projectResult.error, stage);
        showFailure({ block: false, message: errorLine(info, stage) });
        return;
      }
      projectId = projectResult.data.id;

      stage = "create_request";
      const designRunResult = await designRunApi.create({
        project_id: projectId,
        request,
        targets: selectedPlatforms.map((platform) =>
          platform === "claude_code" ? "claude" : platform,
        ),
        // Look for a matching library skill first (P0-6). The job page shows the match step only
        // when the library has real candidates; otherwise it continues with a new skill.
        gap_check_enabled: true,
      });
      if (designRunResult.response.status === 401) {
        clearAccessToken();
        router.replace("/auth/sign-in");
        return;
      }
      if (designRunResult.error || !designRunResult.response.ok || !designRunResult.data?.id) {
        const info = classifyApiError(designRunResult.response, designRunResult.error, stage);
        // The project was made only for this request. When the request is refused (blocked or
        // invalid), nothing else will use it, so remove it rather than leave an orphan in My
        // Skills. On a 5xx the run may still exist server-side, so the project stays.
        if (isBlock(info) || info.kind === "invalid") {
          await removeProject(projectId);
        }
        showFailure(
          isBlock(info)
            ? { block: true, text: describeApiError(info, stage) }
            : { block: false, message: errorLine(info, stage) },
        );
        return;
      }

      try {
        window.sessionStorage.setItem(
          designTargetsKey(designRunResult.data.id),
          JSON.stringify(selectedPlatforms),
        );
      } catch {
        showFailure({
          block: false,
          message: text.targetsNotSaved,
        });
      }
      router.push(`/skills/jobs/${encodeURIComponent(designRunResult.data.id)}`);
    } catch (error) {
      showFailure({ block: false, message: errorLine(classifyThrown(error, stage), stage) });
    } finally {
      setSubmitting(false);
    }
  }

  async function removeProject(projectId: string) {
    try {
      await projectApi.delete(projectId);
    } catch {
      // Best effort: the block message matters more than the cleanup.
    }
  }

  return (
    <main className="skill-create-page" dir="rtl">
      <header className="skill-create-topbar">
        <Link className="skill-create-brand" href="/" aria-label={text.home}>
          <span className="skill-create-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="skill-create-back" href="/">
          <ArrowRight size={17} />
          <span>{text.back}</span>
        </Link>
      </header>

      <div className="skill-create-main">
        <div className="skill-create-step">
          <span className="skill-create-step-number">{text.stepNumber}</span>
          <span>{text.step}</span>
        </div>

        <div className="skill-create-heading">
          <div className="skill-create-symbol">
            <Sparkles size={21} strokeWidth={1.7} />
          </div>
          <h1>{text.title}</h1>
          <p>{text.intro}</p>
        </div>

        {/* method/action: if a click ever lands before React attaches onSubmit, the browser posts
            back to this page instead of a GET that reloads it with "?" (issue 1). The fields have
            no name, so nothing is sent; the submit button stays disabled until hydration. */}
        <form
          className="skill-create-form"
          method="post"
          action="/skills/new"
          onSubmit={handleSubmit}
          noValidate
          aria-busy={submitting}
        >
          <section className="skill-create-section">
            <label className="skill-create-label" htmlFor="skill-description">
              {text.descriptionLabel}
              <span className="skill-create-required">{text.required}</span>
            </label>
            <textarea
              id="skill-description"
              className="skill-create-textarea"
              value={description}
              onChange={(event) => {
                setDescription(event.target.value);
                clearFailure();
              }}
              maxLength={3900}
              placeholder={text.descriptionPlaceholder}
              rows={5}
              aria-invalid={attempted && !hasDescription}
              aria-describedby={
                attempted && !hasDescription
                  ? "skill-description-hint skill-description-error"
                  : "skill-description-hint"
              }
            />
            <div className="skill-create-field-footer">
              <span id="skill-description-hint">{text.descriptionHint}</span>
              <span>{text.characters(description.length)}</span>
            </div>
            {attempted && !hasDescription && (
              <p className="skill-create-field-error" id="skill-description-error" role="alert">
                {text.descriptionError}
              </p>
            )}
          </section>

          <fieldset
            className="skill-create-section skill-create-fieldset"
            aria-describedby={attempted && !kind ? "skill-kind-error" : undefined}
          >
            <legend className="skill-create-label">{text.kindLegend}</legend>
            <div className="skill-kind-grid">
              {skillKinds.map(({ id, icon: Icon }) => (
                <button
                  className={`skill-choice ${kind === id ? "skill-choice-selected" : ""}`}
                  key={id}
                  type="button"
                  aria-pressed={kind === id}
                  onClick={() => {
                    setKind(id);
                    clearFailure();
                  }}
                >
                  <span className="skill-choice-icon">
                    <Icon size={19} strokeWidth={1.8} />
                  </span>
                  <span className="skill-choice-copy">
                    <strong>{text.kinds[id].title}</strong>
                    <small>{text.kinds[id].detail}</small>
                  </span>
                  <span className="skill-choice-check" aria-hidden="true">
                    {kind === id && <Check size={14} />}
                  </span>
                </button>
              ))}
            </div>
            {attempted && !kind && (
              <p className="skill-create-field-error" id="skill-kind-error" role="alert">
                {text.kindError}
              </p>
            )}
          </fieldset>

          <fieldset
            className="skill-create-section skill-create-fieldset"
            aria-describedby={
              attempted && !hasPlatform
                ? "skill-platform-hint skill-platform-error"
                : "skill-platform-hint"
            }
          >
            <legend className="skill-create-label">{text.platformLegend}</legend>
            <p className="skill-create-section-hint" id="skill-platform-hint">
              {text.platformHint}
            </p>
            <div className="platform-choice-grid">
              {platforms.map(({ id, title }) => {
                const selected = selectedPlatforms.includes(id);
                return (
                  <button
                    className={`platform-choice ${selected ? "platform-choice-selected" : ""}`}
                    key={id}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => togglePlatform(id)}
                  >
                    <span className="platform-choice-logo" aria-hidden="true">
                      {id === "claude_code" ? <Sparkles size={19} /> : <Boxes size={19} />}
                    </span>
                    <span className="platform-choice-copy">
                      <strong>{title}</strong>
                      <small>{text.platforms[id]}</small>
                    </span>
                    <span className="platform-choice-check" aria-hidden="true">
                      {selected && <Check size={14} />}
                    </span>
                  </button>
                );
              })}
            </div>
            {attempted && !hasPlatform && (
              <p className="skill-create-field-error" id="skill-platform-error" role="alert">
                {text.platformError}
              </p>
            )}
          </fieldset>

          <div className="skill-create-submit-row">
            <p className="skill-create-privacy">
              <BookOpenCheck size={16} />
              {text.reviewNote}
            </p>
            <button
              className="skill-create-submit"
              type="submit"
              disabled={!hydrated || submitting}
              aria-busy={submitting}
            >
              <span>{submitting ? text.submitting : text.submit}</span>
              {submitting ? (
                <LoaderCircle size={17} className="job-progress-spinner" aria-hidden="true" />
              ) : (
                <ArrowRight size={17} aria-hidden="true" />
              )}
            </button>
          </div>
          {submitting && (
            <p className="sr-only" role="status">
              {text.submitting}
            </p>
          )}
          {failure?.block ? (
            <SafetyBlockPanel text={failure.text} panelRef={failureRef} />
          ) : failure ? (
            <div
              className="skill-create-field-error skill-create-submit-error"
              role="alert"
              tabIndex={-1}
              ref={failureRef}
            >
              {failure.message}
            </div>
          ) : null}
        </form>
      </div>
    </main>
  );
}
