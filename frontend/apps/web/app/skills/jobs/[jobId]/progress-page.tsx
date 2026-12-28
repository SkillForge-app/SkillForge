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
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { designRunsApi, type DesignRun } from "@/lib/api/design-runs";
import { consumeEventStream } from "@/lib/api/event-stream";

type RunStatus =
  "queued" | "running" | "needs_input" | "completed" | "blocked" | "retry_later" | "failed";
type ProgressRun = Omit<
  Pick<DesignRun, "id" | "status" | "progress" | "questions" | "user_message">,
  "status"
> & { status: RunStatus };
type ProgressEvent = DesignRun["progress"][number];

const api = designRunsApi(createApiClient());

const streamingStatuses = new Set<RunStatus>(["queued", "running"]);
const knownStatuses = new Set<RunStatus>([
  "queued",
  "running",
  "needs_input",
  "completed",
  "blocked",
  "retry_later",
  "failed",
]);
const statusLabels: Record<RunStatus, string> = {
  queued: "ÙÙŠ Ø§Ù†ØªØ¸Ø§Ø± Ø¨Ø¯Ø¡ Ø§Ù„ØªÙ†ÙÙŠØ°",
  running: "Ø¬Ø§Ø±ÙŠ Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©",
  needs_input: "Ø§Ù„Ù…Ù‡Ù…Ø© Ù…Ø­ØªØ§Ø¬Ø© Ø¥Ø¬Ø§Ø¨Ø§ØªÙƒ",
  completed: "Ø§ÙƒØªÙ…Ù„ Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©",
  blocked: "ØªÙˆÙ‚ÙØª Ø§Ù„Ù…Ù‡Ù…Ø© ÙˆØªØ­ØªØ§Ø¬ Ù…Ø±Ø§Ø¬Ø¹Ø©",
  retry_later: "Ø§Ù†ØªÙ‡Ù‰ Ø§Ù„ÙˆÙ‚Øª Ø§Ù„Ù…ØªØ§Ø­ Ù„Ù„Ù…Ù‡Ù…Ø©",
  failed: "ØªØ¹Ø°Ø± Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©",
};
const stepLabels: Record<string, string> = {
  analyze: "ÙÙ‡Ù… Ø§Ù„Ø·Ù„Ø¨",
  clarify: "ØªÙˆØ¶ÙŠØ­ Ø§Ù„Ù…ØªØ·Ù„Ø¨Ø§Øª",
  design: "ØªØµÙ…ÙŠÙ… Ø§Ù„Ù…Ù‡Ø§Ø±Ø©",
};
const stageLabels: Record<string, string> = {
  started: "Ø¨Ø¯Ø£Øª Ø§Ù„Ù…Ø±Ø­Ù„Ø©",
  attempt: "Ù…Ø­Ø§ÙˆÙ„Ø© ØªÙ†ÙÙŠØ°",
  repairing: "Ù…Ø±Ø§Ø¬Ø¹Ø© ÙˆØªØ­Ø³ÙŠÙ†",
  done: "Ø§ÙƒØªÙ…Ù„Øª Ø§Ù„Ù…Ø±Ø­Ù„Ø©",
  failed: "ØªÙˆÙ‚ÙØª Ø§Ù„Ù…Ø±Ø­Ù„Ø©",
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

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<ProgressRun | null> => {
      try {
        const { data, error, response } = await api.get(jobId, { signal });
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
    [jobId],
  );

  useEffect(() => {
    const controller = new AbortController();
    // This effect starts an async status request; refresh updates state after the request settles.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh, refreshKey]);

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
  const isActive = !status || streamingStatuses.has(status);
  const isSuccess = status === "completed";
  const isFailure = status === "failed" || status === "blocked" || status === "retry_later";

  return (
    <main className="job-progress-page" dir="rtl">
      <header className="job-progress-topbar">
        <Link className="job-progress-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="job-progress-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="job-progress-exit" href="/skills/new">
          <ArrowRight size={17} />
          <span>Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ø¥Ù†Ø´Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø©</span>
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
            {loadError
              ? "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ø­Ø§Ù„Ø© Ø§Ù„Ù…Ù‡Ù…Ø©"
              : status
                ? statusLabels[status]
                : "Ø¬Ø§Ø±ÙŠ ØªØ­Ù…ÙŠÙ„ Ø­Ø§Ù„Ø© Ø§Ù„Ù…Ù‡Ù…Ø©"}
          </span>
        </div>
        <h1 id="job-progress-title">
          {loadError
            ? "Ù…Ø´ Ù‚Ø§Ø¯Ø±ÙŠÙ† Ù†Ø¹Ø±Ø¶ Ø­Ø§Ù„Ø© Ø§Ù„Ù…Ù‡Ù…Ø©"
            : status
              ? statusLabels[status]
              : "Ø¨Ù†Ø¬Ù‡Ø² Ù…Ù‡Ø§Ø±ØªÙƒ"}
        </h1>
        <p className="job-progress-intro">
          {loadError
            ? "ØªØ­Ù‚Ù‚ Ù…Ù† Ø§ØªØµØ§Ù„Ùƒ ÙˆØ­Ø§ÙˆÙ„ ØªØ­Ù…ÙŠÙ„ Ø§Ù„Ø­Ø§Ù„Ø© Ù…Ø±Ø© Ø£Ø®Ø±Ù‰. Ù„Ù… Ù†ØºÙŠÙ‘Ø± Ø­Ø§Ù„Ø© Ø§Ù„Ù…Ù‡Ù…Ø© Ø¹Ù„Ù‰ Ø§Ù„Ø®Ø§Ø¯Ù…."
            : status === "needs_input"
              ? run?.questions?.length
                ? `Ø§Ù„Ù…Ù‡Ù…Ø© ØªÙ†ØªØ¸Ø± Ø¥Ø¬Ø§Ø¨Ø§ØªÙƒ. Ø¹Ø¯Ø¯ Ø§Ù„Ø£Ø³Ø¦Ù„Ø©: ${run.questions.length}.`
                : "Ø§Ù„Ù…Ù‡Ù…Ø© ØªÙ†ØªØ¸Ø± Ø§Ø³ØªÙƒÙ…Ø§Ù„ Ø§Ù„Ù…Ø¹Ù„ÙˆÙ…Ø§ØªØŒ Ù„ÙƒÙ† Ù„Ù… ØªØµÙ„ Ø£Ø³Ø¦Ù„Ø© ØµØ§Ù„Ø­Ø© Ù„Ù„Ø¹Ø±Ø¶. Ø§Ø±Ø¬Ø¹ Ù„ØµÙØ­Ø© Ø§Ù„Ø·Ù„Ø¨ ÙˆØ±Ø§Ø¬Ø¹ Ø­Ø§Ù„ØªÙ‡."
              : status === "retry_later"
                ? "Ø§Ù†ØªÙ‡Ù‰ Ø§Ù„ÙˆÙ‚Øª Ø§Ù„Ù…ØªØ§Ø­ Ù„Ù‡Ø°Ù‡ Ø§Ù„Ù…Ø­Ø§ÙˆÙ„Ø©. Ø§Ø¨Ø¯Ø£ Ø·Ù„Ø¨Ù‹Ø§ Ø¬Ø¯ÙŠØ¯Ù‹Ø§ Ø¨Ø¯Ù„ Ø¥Ø¹Ø§Ø¯Ø© Ø§Ø³ØªØ®Ø¯Ø§Ù… Ù…Ø¹Ø±Ù‘Ù Ø§Ù„Ù…Ù‡Ù…Ø© Ù†ÙØ³Ù‡."
                : isFailure
                  ? "ØªÙˆÙ‚ÙØª Ø§Ù„Ù…Ù‡Ù…Ø©. ÙŠÙ…ÙƒÙ†Ùƒ Ø§Ù„Ø±Ø¬ÙˆØ¹ Ù„Ù„Ø·Ù„Ø¨ Ø£Ùˆ Ø¨Ø¯Ø¡ Ù…Ø­Ø§ÙˆÙ„Ø© Ø¬Ø¯ÙŠØ¯Ø©."
                  : isSuccess
                    ? "Ø§ÙƒØªÙ…Ù„ Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©ØŒ ÙˆØªÙ‚Ø¯Ø± ØªÙØªØ­ Ø§Ù„Ù†ØªÙŠØ¬Ø© Ù„Ù…Ø±Ø§Ø¬Ø¹ØªÙ‡Ø§."
                    : "Ø¨Ù†Ø­Ø¯Ù‘Ø« Ø­Ø§Ù„Ø© Ø§Ù„ØªÙ†ÙÙŠØ° ØªÙ„Ù‚Ø§Ø¦ÙŠÙ‹Ø§. ØªÙ‚Ø¯Ø± ØªØ³ÙŠØ¨ Ø§Ù„ØµÙØ­Ø© ÙˆØªØ±Ø¬Ø¹ Ù„Ù‡Ø§ Ù„Ø§Ø­Ù‚Ù‹Ø§."}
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
            <RefreshCw size={16} /> Ø¥Ø¹Ø§Ø¯Ø© ØªØ­Ù…ÙŠÙ„ Ø§Ù„Ø­Ø§Ù„Ø©
          </button>
        ) : null}

        {!loadError && run && run.progress.length > 0 ? (
          <section className="job-stage-card" aria-labelledby="job-stages-title">
            <div className="job-stage-heading">
              <h2 id="job-stages-title">Ù…Ø±Ø§Ø­Ù„ Ø§Ù„ØªÙ†ÙÙŠØ°</h2>
            </div>
            <ol className="job-stage-list">
              {run.progress.map((event, index) => {
                const step =
                  typeof event.step === "string"
                    ? (stepLabels[event.step] ?? "Ù…Ø±Ø­Ù„Ø© Ø§Ù„ØªÙ†ÙÙŠØ°")
                    : "Ù…Ø±Ø­Ù„Ø© Ø§Ù„ØªÙ†ÙÙŠØ°";
                const stage =
                  typeof event.stage === "string"
                    ? (stageLabels[event.stage] ?? "ØªØ­Ø¯ÙŠØ« Ø§Ù„Ø­Ø§Ù„Ø©")
                    : "ØªØ­Ø¯ÙŠØ« Ø§Ù„Ø­Ø§Ù„Ø©";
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
                      {step} â€” {stage}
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
            <span>Ø¹Ø±Ø¶ Ø§Ù„Ù†ØªÙŠØ¬Ø©</span>
            <ArrowRight size={16} />
          </Link>
        ) : null}
        {status === "needs_input" && run?.questions.length ? (
          <Link
            className="job-primary-action job-result-link"
            href={`/skills/requests/${encodeURIComponent(jobId)}/questions`}
          >
            <span>Ø§Ø³ØªÙƒÙ…Ø§Ù„ Ø§Ù„Ø£Ø³Ø¦Ù„Ø©</span>
            <ArrowRight size={16} />
          </Link>
        ) : null}
        {isFailure ? (
          <section className="job-failure-card" aria-live="polite">
            <span className="job-failure-icon">
              <CircleAlert size={21} />
            </span>
            <div>
              <h2>ØªÙˆÙ‚ÙØª Ø§Ù„Ù…Ù‡Ù…Ø©</h2>
              <p>{run?.user_message || "Ø§Ø±Ø¬Ø¹ Ù„ØµÙØ­Ø© Ø§Ù„Ø·Ù„Ø¨ Ù„Ù…Ø±Ø§Ø¬Ø¹ØªÙ‡ Ø£Ùˆ Ø§Ø¨Ø¯Ø£ Ø·Ù„Ø¨Ù‹Ø§ Ø¬Ø¯ÙŠØ¯Ù‹Ø§."}</p>
              <div className="job-progress-actions">
                <Link className="job-secondary-action" href="/skills/new">
                  Ø¨Ø¯Ø¡ Ø·Ù„Ø¨ Ø¬Ø¯ÙŠØ¯
                </Link>
              </div>
            </div>
          </section>
        ) : null}

        {isActive ? (
          <p className="job-preview-note" role="status">
            {streamState === "connected"
              ? "Ø§Ù„ØªØ­Ø¯ÙŠØ«Ø§Øª Ø§Ù„Ù…Ø¨Ø§Ø´Ø±Ø© Ù…ØªØµÙ„Ø©."
              : streamState === "reconnecting"
                ? "Ø§Ù„Ø§ØªØµØ§Ù„ Ø§Ù†Ù‚Ø·Ø¹Ø› Ø¨Ù†Ø­Ø§ÙˆÙ„ Ù†Ø±Ø¬Ø¹ ØªÙ„Ù‚Ø§Ø¦ÙŠÙ‹Ø§."
                : "Ø¬Ø§Ø±Ù Ø§Ù„Ø§ØªØµØ§Ù„ Ø¨Ø§Ù„ØªØ­Ø¯ÙŠØ«Ø§Øª Ø§Ù„Ù…Ø¨Ø§Ø´Ø±Ø©."}{" "}
            Ø§Ù„Ø­Ø§Ù„Ø© Ø§Ù„Ù†Ù‡Ø§Ø¦ÙŠØ© Ø¨ØªØªØ­Ø¯Ø¯ Ù…Ù† Ø­Ø§Ù„Ø© Ø§Ù„Ù…Ù‡Ù…Ø©.
          </p>
        ) : null}
        <p className="job-id-label">
          Ù…Ø¹Ø±Ù‘Ù Ø§Ù„Ù…Ù‡Ù…Ø©: <span dir="ltr">{jobId}</span>
        </p>
      </section>
    </main>
  );
}

