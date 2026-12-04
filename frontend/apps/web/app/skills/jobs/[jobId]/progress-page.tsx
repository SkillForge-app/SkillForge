"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, CircleAlert, CircleCheck, LoaderCircle, RefreshCw, Sparkles } from "lucide-react";
import { createApiClient } from "@/lib/api/client";
import { designRunsApi, type DesignRun } from "@/lib/api/design-runs";

type RunStatus = "queued" | "running" | "needs_input" | "completed" | "blocked" | "retry_later" | "failed";
type ProgressRun = Omit<Pick<DesignRun, "id" | "status" | "progress" | "questions" | "user_message">, "status"> & { status: RunStatus };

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
  queued: "في انتظار بدء التنفيذ",
  running: "جاري إنشاء المهارة",
  needs_input: "المهمة محتاجة إجاباتك",
  completed: "اكتمل إنشاء المهارة",
  blocked: "توقفت المهمة وتحتاج مراجعة",
  retry_later: "انتهى الوقت المتاح للمهمة",
  failed: "تعذر إنشاء المهارة",
};
const stepLabels: Record<string, string> = {
  analyze: "فهم الطلب",
  clarify: "توضيح المتطلبات",
  design: "تصميم المهارة",
};
const stageLabels: Record<string, string> = {
  started: "بدأت المرحلة",
  attempt: "محاولة تنفيذ",
  repairing: "مراجعة وتحسين",
  done: "اكتملت المرحلة",
  failed: "توقفت المرحلة",
};

function isRunStatus(value: unknown): value is RunStatus {
  return typeof value === "string" && knownStatuses.has(value as RunStatus);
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
  ) return null;
  const progress = run.progress.filter(
    (event): event is Record<string, unknown> => Boolean(event) && typeof event === "object" && !Array.isArray(event),
  );
  return { ...value, progress } as ProgressRun;
}

export default function JobProgressPage({ jobId }: { jobId: string }) {
  const [run, setRun] = useState<ProgressRun | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [streamEnabled, setStreamEnabled] = useState(false);
  const [streamState, setStreamState] = useState<"connecting" | "connected" | "reconnecting" | "closed">("connecting");
  const progressById = useRef(new Map<number, Record<string, unknown>>());
  const initialSnapshot = useRef(true);

  const refresh = useCallback(async (signal?: AbortSignal): Promise<ProgressRun | null> => {
    try {
      const { data, error, response } = await api.get(jobId, { signal });
      if (!response.ok || error) throw new Error(`Run status request failed: ${response.status}`);
      const nextRun = readRun(data);
      if (!nextRun) throw new Error("Run status response did not match the expected contract");
      const nextProgress = new Map<number, Record<string, unknown>>();
      nextRun.progress.forEach((event, index) => nextProgress.set(index + 1, event));
      progressById.current = nextProgress;
      setRun({ ...nextRun, progress: [...nextProgress.entries()].sort(([a], [b]) => a - b).map(([, event]) => event) });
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
  }, [jobId]);

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh, refreshKey]);

  useEffect(() => {
    if (!streamEnabled) {
      setStreamState("closed");
      return;
    }

    const stream = new EventSource(`/backend/api/v1/design-runs/${encodeURIComponent(jobId)}/events`);
    setStreamState("connecting");

    const onOpen = () => setStreamState("connected");
    const onError = () => {
      if (stream.readyState === EventSource.CONNECTING) {
        // EventSource reconnects automatically and sends Last-Event-ID for the last event received.
        setStreamState("reconnecting");
      } else if (stream.readyState === EventSource.CLOSED) {
        setStreamState("closed");
      }
    };
    const onProgress = (rawEvent: Event) => {
      const event = rawEvent as MessageEvent<string>;
      const eventId = Number(event.lastEventId);
      if (!Number.isSafeInteger(eventId) || eventId < 1) return;

      try {
        const payload: unknown = JSON.parse(event.data);
        if (!payload || typeof payload !== "object" || Array.isArray(payload)) return;
        if (progressById.current.has(eventId)) return;
        progressById.current.set(eventId, payload as Record<string, unknown>);
        setRun((current) => current ? {
          ...current,
          progress: [...progressById.current.entries()].sort(([a], [b]) => a - b).map(([, item]) => item),
        } : current);
      } catch {
        // Ignore malformed progress payloads; the Design Run status endpoint remains authoritative.
      }
    };
    const onStatus = () => { void refresh(); };
    const onDone = () => {
      void refresh().finally(() => {
        stream.close();
        setStreamEnabled(false);
        setStreamState("closed");
      });
    };
    const onReset = () => {
      progressById.current.clear();
      setRun((current) => current ? { ...current, progress: [] } : current);
    };
    const onRunError = () => {
      setLoadError(true);
      stream.close();
      setStreamEnabled(false);
      setStreamState("closed");
    };

    stream.addEventListener("open", onOpen);
    stream.addEventListener("error", onError);
    stream.addEventListener("progress", onProgress);
    stream.addEventListener("status", onStatus);
    stream.addEventListener("done", onDone);
    stream.addEventListener("reset", onReset);
    stream.addEventListener("run_error", onRunError);

    return () => stream.close();
  }, [jobId, refresh, streamEnabled]);

  const status = run?.status;
  const isActive = !status || streamingStatuses.has(status);
  const isSuccess = status === "completed";
  const isFailure = status === "failed" || status === "blocked" || status === "retry_later";

  return (
    <main className="job-progress-page" dir="rtl">
      <header className="job-progress-topbar">
        <Link className="job-progress-brand" href="/" aria-label="SkillForge — الرئيسية">
          <span className="job-progress-brand-mark"><Sparkles size={18} /></span>
          <span>skillforge<span className="brand-period">.</span></span>
        </Link>
        <Link className="job-progress-exit" href="/skills/new">
          <ArrowRight size={17} /><span>العودة لإنشاء مهارة</span>
        </Link>
      </header>

      <section className="job-progress-main" aria-labelledby="job-progress-title">
        <div className={`job-progress-status ${isFailure ? "job-progress-status-failed" : isSuccess ? "job-progress-status-ready" : ""}`}>
          {isActive ? <LoaderCircle size={16} className="job-progress-spinner" /> : isFailure ? <CircleAlert size={16} /> : <CircleCheck size={16} />}
          <span>{loadError ? "تعذر تحميل حالة المهمة" : status ? statusLabels[status] : "جاري تحميل حالة المهمة"}</span>
        </div>
        <h1 id="job-progress-title">{loadError ? "مش قادرين نعرض حالة المهمة" : status ? statusLabels[status] : "بنجهز مهارتك"}</h1>
        <p className="job-progress-intro">
          {loadError
            ? "تحقق من اتصالك وحاول تحميل الحالة مرة أخرى. لم نغيّر حالة المهمة على الخادم."
            : status === "needs_input"
              ? run?.questions?.length
                ? `المهمة تنتظر إجاباتك. عدد الأسئلة: ${run.questions.length}.`
                : "المهمة تنتظر استكمال المعلومات، لكن لم تصل أسئلة صالحة للعرض. ارجع لصفحة الطلب وراجع حالته."
              : status === "retry_later"
                ? "انتهى الوقت المتاح لهذه المحاولة. ابدأ طلبًا جديدًا بدل إعادة استخدام معرّف المهمة نفسه."
                : isFailure
                  ? "توقفت المهمة. يمكنك الرجوع للطلب أو بدء محاولة جديدة."
                  : isSuccess
                    ? "اكتمل إنشاء المهارة، وتقدر تفتح النتيجة لمراجعتها."
                    : "بنحدّث حالة التنفيذ تلقائيًا. تقدر تسيب الصفحة وترجع لها لاحقًا."}
        </p>

        {loadError ? (
          <button className="job-primary-action" type="button" onClick={() => { setRun(null); setRefreshKey((key) => key + 1); }}>
            <RefreshCw size={16} /> إعادة تحميل الحالة
          </button>
        ) : null}

        {!loadError && run && run.progress.length > 0 ? (
          <section className="job-stage-card" aria-labelledby="job-stages-title">
            <div className="job-stage-heading"><h2 id="job-stages-title">مراحل التنفيذ</h2></div>
            <ol className="job-stage-list">
              {run.progress.map((event, index) => {
                const step = typeof event.step === "string" ? stepLabels[event.step] ?? "مرحلة التنفيذ" : "مرحلة التنفيذ";
                const stage = typeof event.stage === "string" ? stageLabels[event.stage] ?? "تحديث الحالة" : "تحديث الحالة";
                return <li className="job-stage job-stage-complete" key={`${index}-${event.step}-${event.stage}`}>
                  <span className="job-stage-icon" aria-hidden="true"><CircleCheck size={15} /></span>
                  <span>{step} — {stage}{typeof event.attempt === "number" ? ` (${event.attempt})` : ""}</span>
                </li>;
              })}
            </ol>
          </section>
        ) : null}

        {isSuccess ? (
          <Link className="job-primary-action job-result-link" href={`/skills/jobs/${encodeURIComponent(jobId)}/result`}>
            <span>عرض النتيجة</span><ArrowRight size={16} />
          </Link>
        ) : null}
        {isFailure ? (
          <section className="job-failure-card" aria-live="polite">
            <span className="job-failure-icon"><CircleAlert size={21} /></span>
            <div><h2>توقفت المهمة</h2><p>{run?.user_message || "ارجع لصفحة الطلب لمراجعته أو ابدأ طلبًا جديدًا."}</p>
              <div className="job-progress-actions"><Link className="job-secondary-action" href="/skills/new">بدء طلب جديد</Link></div>
            </div>
          </section>
        ) : null}

        {isActive ? <p className="job-preview-note" role="status">{streamState === "connected" ? "التحديثات المباشرة متصلة." : streamState === "reconnecting" ? "الاتصال انقطع؛ بنحاول نرجع تلقائيًا." : "جارٍ الاتصال بالتحديثات المباشرة."} الحالة النهائية بتتحدد من حالة المهمة.</p> : null}
        <p className="job-id-label">معرّف المهمة: <span dir="ltr">{jobId}</span></p>
      </section>
    </main>
  );
}
