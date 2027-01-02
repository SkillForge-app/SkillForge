"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  CircleAlert,
  CircleCheck,
  LoaderCircle,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import SafetyBlockPanel from "@/components/safety-block-panel";
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { designRunsApi, type DesignRun } from "@/lib/api/design-runs";
import { describeStoppedRun, errorLine } from "@/lib/api/errors";
import { consumeEventStream } from "@/lib/api/event-stream";
import { resolveGapCheck } from "@/lib/gap-check";

type RunStatus =
  | "queued"
  | "running"
  | "needs_input"
  | "awaiting_decision"
  | "completed"
  | "blocked"
  | "retry_later"
  | "failed";
type ProgressRun = Omit<
  Pick<DesignRun, "id" | "status" | "progress" | "questions" | "user_message" | "error_code">,
  "status"
> & { status: RunStatus };
type ProgressEvent = DesignRun["progress"][number];

const api = designRunsApi(createApiClient());

const streamingStatuses = new Set<RunStatus>(["queued", "running"]);
const knownStatuses = new Set<RunStatus>([
  "queued",
  "running",
  "needs_input",
  "awaiting_decision",
  "completed",
  "blocked",
  "retry_later",
  "failed",
]);

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  exit: "العودة لإنشاء مهارة",
  status: {
    queued: "في انتظار بدء التنفيذ",
    running: "جاري إنشاء المهارة",
    needs_input: "المهمة محتاجة إجاباتك",
    awaiting_decision: "بندوّر في المكتبة على مهارة مشابهة",
    completed: "اكتمل إنشاء المهارة",
    blocked: "توقفت المهمة وتحتاج مراجعة",
    retry_later: "انتهى الوقت المتاح للمهمة",
    failed: "تعذر إنشاء المهارة",
  } satisfies Record<RunStatus, string>,
  steps: {
    analyze: "فهم الطلب",
    clarify: "توضيح المتطلبات",
    design: "تصميم المهارة",
  } as Record<string, string>,
  stages: {
    started: "بدأت المرحلة",
    attempt: "محاولة تنفيذ",
    repairing: "مراجعة وتحسين",
    done: "اكتملت المرحلة",
    failed: "توقفت المرحلة",
  } as Record<string, string>,
  loadFailedBadge: "تعذر تحميل حالة المهمة",
  loadingBadge: "جاري تحميل حالة المهمة",
  loadFailedTitle: "مش قادرين نعرض حالة المهمة",
  loadingTitle: "بنجهز مهارتك",
  loadFailedIntro: "تحقق من اتصالك وحاول تحميل الحالة مرة أخرى. لم نغيّر حالة المهمة على الخادم.",
  needsInputIntro: (count: number) => `المهمة تنتظر إجاباتك. عدد الأسئلة: ${count}.`,
  needsInputEmptyIntro:
    "المهمة تنتظر استكمال المعلومات، لكن لم تصل أسئلة صالحة للعرض. ارجع لصفحة الطلب وراجع حالته.",
  awaitingDecisionIntro:
    "بنشوف لو في مهارة منشورة في المكتبة تنفع لطلبك. لو مفيش، هنكمّل بإنشاء مهارة جديدة على طول.",
  retryLaterIntro:
    "انتهى الوقت المتاح لهذه المحاولة. ابدأ طلبًا جديدًا بدل إعادة استخدام معرّف المهمة نفسه.",
  failureIntro: "توقفت المهمة. يمكنك الرجوع للطلب أو بدء محاولة جديدة.",
  successIntro: "اكتمل إنشاء المهارة، وتقدر تفتح النتيجة لمراجعتها.",
  activeIntro: "بنحدّث حالة التنفيذ تلقائيًا. تقدر تسيب الصفحة وترجع لها لاحقًا.",
  reload: "إعادة تحميل الحالة",
  retryGapCheck: "حاول تاني",
  stagesTitle: "مراحل التنفيذ",
  stepFallback: "مرحلة التنفيذ",
  stageFallback: "تحديث الحالة",
  viewResult: "عرض النتيجة",
  answerQuestions: "استكمال الأسئلة",
  newRequest: "بدء طلب جديد",
  streamConnected: "التحديثات المباشرة متصلة.",
  streamReconnecting: "الاتصال انقطع؛ بنحاول نرجع تلقائيًا.",
  streamConnecting: "جارٍ الاتصال بالتحديثات المباشرة.",
  streamNote: "الحالة النهائية بتتحدد من حالة المهمة.",
  jobId: "معرّف المهمة:",
};

function isRunStatus(value: unknown): value is RunStatus {
  return typeof value === "string" && knownStatuses.has(value as RunStatus);
}

function isProgressEvent(value: unknown): value is ProgressEvent {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const event = value as Record<string, unknown>;
  return (
    (event.step === "analyze" || event.step === "clarify" || event.step === "design") &&
    (event.stage === "started" ||
      event.stage === "attempt" ||
      event.stage === "repairing" ||
      event.stage === "done" ||
      event.stage === "failed") &&
    typeof event.message === "string" &&
    (event.attempt === undefined ||
      event.attempt === null ||
      (typeof event.attempt === "number" && Number.isInteger(event.attempt)))
  );
}

function readRun(value: unknown): ProgressRun | null {
  if (!value || typeof value !== "object") return null;
  const run = value as Record<string, unknown>;
  if (
    typeof run.id !== "string" ||
    !isRunStatus(run.status) ||
    !Array.isArray(run.progress) ||
    !Array.isArray(run.questions) ||
    (run.user_message !== null && typeof run.user_message !== "string")
  )
    return null;
  const progress = run.progress.filter(isProgressEvent);
  return { ...value, progress } as ProgressRun;
}

export default function JobProgressPage({ jobId }: { jobId: string }) {
  const router = useRouter();
  const [run, setRun] = useState<ProgressRun | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [streamEnabled, setStreamEnabled] = useState(false);
  const [connectionState, setConnectionState] = useState<
    "connecting" | "connected" | "reconnecting" | "closed"
  >("connecting");
  const streamState = streamEnabled ? connectionState : "closed";
  const progressById = useRef(new Map<number, ProgressEvent>());
  const initialSnapshot = useRef(true);
  const [gapError, setGapError] = useState<string | null>(null);
  const [gapAttempt, setGapAttempt] = useState(0);

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<ProgressRun | null> => {
      try {
        if (!getAccessToken()) {
          router.replace("/auth/sign-in");
          return null;
        }
        const { data, error, response } = await api.get(jobId, { signal });
        if (response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return null;
        }
        if (!response.ok || error) throw new Error(`Run status request failed: ${response.status}`);
        const nextRun = readRun(data);
        if (!nextRun) throw new Error("Run status response did not match the expected contract");
        const nextProgress = new Map<number, ProgressEvent>();
        nextRun.progress.forEach((event, index) => nextProgress.set(index + 1, event));
        progressById.current = nextProgress;
        setRun({
          ...nextRun,
          progress: [...nextProgress.entries()].sort(([a], [b]) => a - b).map(([, event]) => event),
        });
        if (initialSnapshot.current) {
          initialSnapshot.current = false;
          setStreamEnabled(streamingStatuses.has(nextRun.status));
        } else if (streamingStatuses.has(nextRun.status)) {
          setStreamEnabled(true);
        }
        setLoadError(false);
        return nextRun;
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") return null;
        setLoadError(true);
        return null;
      }
    },
    [jobId, router],
  );

  useEffect(() => {
    if (!getAccessToken()) {
      router.replace("/auth/sign-in");
      return;
    }
    const controller = new AbortController();
    // This effect starts an async status request; refresh updates state after the request settles.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh, refreshKey, router]);

  // awaiting_decision: show the match page only for real library candidates; otherwise continue
  // as a new skill at once (lib/gap-check.ts).
  const awaitingDecision = run?.status === "awaiting_decision";
  useEffect(() => {
    if (!awaitingDecision) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const outcome = await resolveGapCheck(api, jobId, controller.signal);
        if (controller.signal.aborted) return;
        if (outcome.kind === "unauthorized") {
          clearAccessToken();
          router.replace("/auth/sign-in");
        } else if (outcome.kind === "candidates") {
          router.replace(`/skills/requests/${encodeURIComponent(jobId)}/match`);
        } else if (outcome.kind === "generated") {
          setGapError(null);
          await refresh();
        } else {
          setGapError(errorLine(outcome.info, outcome.context));
        }
      } catch (error) {
        if (!(error instanceof DOMException && error.name === "AbortError")) throw error;
      }
    })();
    return () => controller.abort();
  }, [awaitingDecision, gapAttempt, jobId, refresh, router]);

  useEffect(() => {
    if (!streamEnabled) return;

    const controller = new AbortController();
    void consumeEventStream(`/api/v1/design-runs/${encodeURIComponent(jobId)}/events`, {
      signal: controller.signal,
      getToken: getAccessToken,
      onConnectionState: setConnectionState,
      onHttpError: (statusCode) => {
        setLoadError(true);
        if (statusCode === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
        }
      },
      onEvent: (event) => {
        if (event.event === "progress") {
          const eventId = Number(event.id);
          if (!Number.isSafeInteger(eventId) || eventId < 1) return;

          try {
            const payload: unknown = JSON.parse(event.data);
            if (!isProgressEvent(payload) || progressById.current.has(eventId)) return;
            progressById.current.set(eventId, payload);
            setRun((current) =>
              current
                ? {
                    ...current,
                    progress: [...progressById.current.entries()]
                      .sort(([a], [b]) => a - b)
                      .map(([, item]) => item),
                  }
                : current,
            );
          } catch {
            // Ignore malformed progress payloads; the Design Run status endpoint remains authoritative.
          }
        } else if (event.event === "status") {
          void refresh();
        } else if (event.event === "done") {
          void refresh().finally(() => setStreamEnabled(false));
          return true;
        } else if (event.event === "reset") {
          progressById.current.clear();
          setRun((current) => (current ? { ...current, progress: [] } : current));
        } else if (event.event === "run_error") {
          setLoadError(true);
          setStreamEnabled(false);
          return true;
        }
      },
    });

    return () => controller.abort();
  }, [jobId, refresh, router, streamEnabled]);

  const status = run?.status;
  const isStreaming = !status || streamingStatuses.has(status);
  const isActive = isStreaming || status === "awaiting_decision";
  const isSuccess = status === "completed";
  const isFailure = status === "failed" || status === "blocked" || status === "retry_later";
  const stopped =
    status === "failed" || status === "blocked" || status === "retry_later"
      ? describeStoppedRun(status, run?.error_code)
      : null;

  return (
    <main className="job-progress-page" dir="rtl">
      <header className="job-progress-topbar">
        <Link className="job-progress-brand" href="/" aria-label={text.home}>
          <span className="job-progress-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="job-progress-exit" href="/skills/new">
          <ArrowRight size={17} />
          <span>{text.exit}</span>
        </Link>
      </header>

      <section className="job-progress-main" aria-labelledby="job-progress-title">
        <div
          className={`job-progress-status ${isFailure ? "job-progress-status-failed" : isSuccess ? "job-progress-status-ready" : ""}`}
        >
          {isActive ? (
            <LoaderCircle size={16} className="job-progress-spinner" />
          ) : isFailure ? (
            <CircleAlert size={16} />
          ) : (
            <CircleCheck size={16} />
          )}
          <span>
            {loadError ? text.loadFailedBadge : status ? text.status[status] : text.loadingBadge}
          </span>
        </div>
        <h1 id="job-progress-title">
          {loadError ? text.loadFailedTitle : status ? text.status[status] : text.loadingTitle}
        </h1>
        <p className="job-progress-intro">
          {loadError
            ? text.loadFailedIntro
            : status === "needs_input"
              ? run?.questions?.length
                ? text.needsInputIntro(run.questions.length)
                : text.needsInputEmptyIntro
              : status === "awaiting_decision"
                ? text.awaitingDecisionIntro
                : status === "retry_later"
                  ? text.retryLaterIntro
                  : isFailure
                    ? text.failureIntro
                    : isSuccess
                      ? text.successIntro
                      : text.activeIntro}
        </p>

        {loadError ? (
          <button
            className="job-primary-action"
            type="button"
            onClick={() => {
              setRun(null);
              setRefreshKey((key) => key + 1);
            }}
          >
            <RefreshCw size={16} /> {text.reload}
          </button>
        ) : null}

        {!loadError && awaitingDecision && gapError ? (
          <section className="job-failure-card" role="alert">
            <span className="job-failure-icon">
              <CircleAlert size={21} />
            </span>
            <div>
              <p>{gapError}</p>
              <div className="job-progress-actions">
                <button
                  className="job-secondary-action"
                  type="button"
                  onClick={() => {
                    setGapError(null);
                    setGapAttempt((attempt) => attempt + 1);
                  }}
                >
                  {text.retryGapCheck}
                </button>
              </div>
            </div>
          </section>
        ) : null}

        {!loadError && run && run.progress.length > 0 ? (
          <section className="job-stage-card" aria-labelledby="job-stages-title">
            <div className="job-stage-heading">
              <h2 id="job-stages-title">{text.stagesTitle}</h2>
            </div>
            <ol className="job-stage-list">
              {run.progress.map((event, index) => {
                const step =
                  typeof event.step === "string"
                    ? (text.steps[event.step] ?? text.stepFallback)
                    : text.stepFallback;
                const stage =
                  typeof event.stage === "string"
                    ? (text.stages[event.stage] ?? text.stageFallback)
                    : text.stageFallback;
                return (
                  <li
                    className="job-stage job-stage-complete"
                    data-step={event.step}
                    data-stage={event.stage}
                    key={`${index}-${event.step}-${event.stage}`}
                  >
                    <span className="job-stage-icon" aria-hidden="true">
                      <CircleCheck size={15} />
                    </span>
                    <span>
                      {step} — {stage}
                      {typeof event.attempt === "number" ? ` (${event.attempt})` : ""}
                    </span>
                  </li>
                );
              })}
            </ol>
          </section>
        ) : null}

        {isSuccess ? (
          <Link
            className="job-primary-action job-result-link"
            href={`/skills/jobs/${encodeURIComponent(jobId)}/result`}
          >
            <span>{text.viewResult}</span>
            <ArrowRight size={16} />
          </Link>
        ) : null}
        {status === "needs_input" && run?.questions.length ? (
          <Link
            className="job-primary-action job-result-link"
            href={`/skills/requests/${encodeURIComponent(jobId)}/questions`}
          >
            <span>{text.answerQuestions}</span>
            <ArrowRight size={16} />
          </Link>
        ) : null}
        {stopped?.block ? (
          <SafetyBlockPanel
            text={stopped}
            actions={
              <Link className="job-secondary-action" href="/skills/new">
                {text.newRequest}
              </Link>
            }
          />
        ) : stopped ? (
          <section className="job-failure-card" aria-live="polite">
            <span className="job-failure-icon">
              <CircleAlert size={21} />
            </span>
            <div>
              <h2>{stopped.title}</h2>
              <p>{stopped.message}</p>
              <div className="job-progress-actions">
                <Link className="job-secondary-action" href="/skills/new">
                  {text.newRequest}
                </Link>
              </div>
            </div>
          </section>
        ) : null}

        {isStreaming ? (
          <p className="job-preview-note" role="status">
            {streamState === "connected"
              ? text.streamConnected
              : streamState === "reconnecting"
                ? text.streamReconnecting
                : text.streamConnecting}{" "}
            {text.streamNote}
          </p>
        ) : null}
        <p className="job-id-label">
          {text.jobId} <span dir="ltr">{jobId}</span>
        </p>
      </section>
    </main>
  );
}
