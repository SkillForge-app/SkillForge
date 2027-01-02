"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Boxes,
  Check,
  Download,
  FileCode2,
  LoaderCircle,
  Sparkles,
} from "lucide-react";
import SafetyBlockPanel from "@/components/safety-block-panel";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi } from "@/lib/api/design-runs";
import {
  classifyApiError,
  classifyThrown,
  describeApiError,
  errorLine,
  isBlock,
  type ErrorText,
} from "@/lib/api/errors";
import { downloadRunZip, runsApi } from "@/lib/api/runs";
import type { components } from "@/lib/api/schema";
import { compilationRunsKey, readReviewedSpecVersion } from "@/lib/skill-session";

type TargetPlatform = components["schemas"]["RunCreate"]["target_platform"];
type CompilationStatus = components["schemas"]["RunResponse"]["status"];
type PackageState = {
  target: TargetPlatform;
  runId: string | null;
  status: CompilationStatus | "starting";
};

const targetsKey = (designRunId: string) => `skillforge_design_targets:${designRunId}`;
const targetInfo: Record<TargetPlatform, { title: string; icon: typeof Sparkles }> = {
  claude_code: { title: "Claude Code", icon: Sparkles },
  codex: { title: "Codex", icon: Boxes },
  chatgpt: { title: "ChatGPT", icon: Sparkles },
  generic: { title: "Generic", icon: FileCode2 },
};

const client = createApiClient();
const designRuns = designRunsApi(client);
const compilationRuns = runsApi(client);

function readTargets(designRunId: string): TargetPlatform[] {
  try {
    const saved: unknown = JSON.parse(
      window.sessionStorage.getItem(targetsKey(designRunId)) ?? "null",
    );
    if (Array.isArray(saved)) {
      const valid = saved.filter(
        (target): target is TargetPlatform =>
          typeof target === "string" && Object.hasOwn(targetInfo, target),
      );
      if (valid.length) return [...new Set(valid)];
    }
  } catch {
    // Fall back to the Backend's default target when session storage is unavailable.
  }
  return ["claude_code"];
}

function readCachedRunIds(designRunId: string): Partial<Record<TargetPlatform, string>> {
  try {
    const value: unknown = JSON.parse(
      window.sessionStorage.getItem(compilationRunsKey(designRunId)) ?? "{}",
    );
    if (!value || typeof value !== "object" || Array.isArray(value)) return {};
    return Object.fromEntries(
      Object.entries(value).filter(
        ([target, runId]) => Object.hasOwn(targetInfo, target) && typeof runId === "string",
      ),
    ) as Partial<Record<TargetPlatform, string>>;
  } catch {
    return {};
  }
}

function saveCachedRunIds(designRunId: string, runIds: Partial<Record<TargetPlatform, string>>) {
  try {
    window.sessionStorage.setItem(compilationRunsKey(designRunId), JSON.stringify(runIds));
  } catch {
    // The current screen can still finish even if the browser cannot persist this cache.
  }
}

/** An error whose message is already the Arabic text to show. */
class ShownError extends Error {}

function delay(milliseconds: number, signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    const finish = () => {
      window.clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    };
    const timer = window.setTimeout(finish, milliseconds);
    signal.addEventListener("abort", finish, { once: true });
  });
}

export default function SkillResultView({ jobId }: { jobId: string }) {
  const router = useRouter();
  const [packages, setPackages] = useState<PackageState[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState<ErrorText | null>(null);
  const [downloading, setDownloading] = useState<TargetPlatform | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    async function loadPackages() {
      try {
        const designResult = await designRuns.get(jobId, { signal: controller.signal });
        if (!designResult.response.ok || designResult.error || !designResult.data) {
          if (designResult.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new ShownError(
            errorLine(classifyApiError(designResult.response, designResult.error), "load_result"),
          );
        }

        const designRun = designResult.data;
        if (designRun.status === "needs_input") {
          router.replace(`/skills/requests/${encodeURIComponent(jobId)}/questions`);
          return;
        }
        if (designRun.status !== "completed" || !designRun.spec_version_id) {
          throw new ShownError("الطلب لسه ما اكتملش أو مفيش نسخة جاهزة للبناء.");
        }

        const targets = readTargets(jobId);
        // A version saved on the review page replaces the one the design run produced.
        const specVersionId = readReviewedSpecVersion(jobId) ?? designRun.spec_version_id;
        const runIds = readCachedRunIds(jobId);
        setPackages(
          targets.map((target) => ({ target, runId: runIds[target] ?? null, status: "starting" })),
        );

        for (const target of targets) {
          if (runIds[target]) continue;
          const created = await compilationRuns.create(
            {
              project_id: designRun.project_id,
              spec_version_id: specVersionId,
              target_platform: target,
            },
            controller.signal,
          );
          if (!created.response.ok || created.error || !created.data?.id) {
            if (created.response.status === 401) {
              clearAccessToken();
              router.replace("/auth/sign-in");
              return;
            }
            const info = classifyApiError(created.response, created.error, "package");
            if (isBlock(info)) {
              if (active) setBlocked(describeApiError(info, "package"));
              return;
            }
            throw new ShownError(errorLine(info, "package", { target: targetInfo[target].title }));
          }
          runIds[target] = created.data.id;
          saveCachedRunIds(jobId, runIds);
          if (active) {
            setPackages((current) =>
              current.map((item) =>
                item.target === target
                  ? { ...item, runId: created.data.id, status: created.data.status }
                  : item,
              ),
            );
          }
        }

        const entries = targets
          .map((target) => ({ target, runId: runIds[target] }))
          .filter((entry): entry is { target: TargetPlatform; runId: string } =>
            Boolean(entry.runId),
          );
        for (let attempt = 0; attempt < 80 && active; attempt += 1) {
          const statuses = await Promise.all(
            entries.map(async ({ target, runId }) => {
              const result = await compilationRuns.get(runId, controller.signal);
              if (!result.response.ok || result.error || !result.data) {
                if (result.response.status === 401) {
                  clearAccessToken();
                  router.replace("/auth/sign-in");
                  throw new ShownError(
                    errorLine(classifyApiError(result.response), "check_package"),
                  );
                }
                throw new ShownError(
                  errorLine(classifyApiError(result.response, result.error), "check_package", {
                    target: targetInfo[target].title,
                  }),
                );
              }
              return { target, runId, status: result.data.status };
            }),
          );
          if (!active) return;
          setPackages(statuses);
          if (statuses.every((item) => item.status === "completed" || item.status === "failed"))
            return;
          await delay(1500, controller.signal);
        }
        if (active) setError("تجهيز الملفات بياخد وقت أطول من المعتاد. ارجع للصفحة بعد شوية.");
      } catch (loadError) {
        if (!active || (loadError instanceof DOMException && loadError.name === "AbortError"))
          return;
        setError(
          loadError instanceof ShownError
            ? loadError.message
            : errorLine(classifyThrown(loadError), "load_result"),
        );
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadPackages();
    return () => {
      active = false;
      controller.abort();
    };
  }, [jobId, router]);

  async function handleDownload(target: TargetPlatform, runId: string) {
    if (downloading) return;
    setDownloading(target);
    setError("");
    try {
      await downloadRunZip(runId);
    } catch (downloadError) {
      const info = classifyThrown(downloadError, "download");
      if (info.kind === "unauthorized") {
        clearAccessToken();
        router.replace("/auth/sign-in");
      } else {
        setError(errorLine(info, "download"));
      }
    } finally {
      setDownloading(null);
    }
  }

  const allFailed = packages.length > 0 && packages.every((item) => item.status === "failed");
  const hasFailed = packages.some((item) => item.status === "failed");
  const showFailed = hasFailed || Boolean(blocked) || (Boolean(error) && !loading);

  return (
    <main className="skill-result-page" dir="rtl">
      <header className="skill-result-topbar">
        <Link className="skill-result-brand" href="/" aria-label="SkillForge — الرئيسية">
          <span className="skill-result-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="skill-result-back" href={`/skills/jobs/${encodeURIComponent(jobId)}`}>
          <ArrowRight size={17} />
          <span>العودة للتقدم</span>
        </Link>
      </header>

      <section className="skill-result-main" aria-live="polite" aria-busy={loading}>
        <div className="skill-result-state">
          <div
            className={`skill-result-status-icon ${showFailed ? "skill-result-status-failed" : loading ? "skill-result-status-pending" : "skill-result-status-ready"}`}
          >
            {showFailed ? (
              <AlertCircle size={23} />
            ) : loading ? (
              <LoaderCircle size={23} />
            ) : (
              <Check size={23} />
            )}
          </div>
          <span className="skill-result-eyebrow">طلب إنشاء المهارة</span>
          <h1>
            {showFailed ? "ماقدرناش نجهّز الحزم" : loading ? "بنجهّز حزم المهارة" : "الحزم جاهزة"}
          </h1>
          <p className="skill-result-description">
            {loading
              ? "بنحوّل نسخة المهارة إلى ملفات قابلة للتنزيل. تقدر تسيب الصفحة وترجع لها."
              : showFailed
                ? "حصلت مشكلة أثناء البناء. جرّب تاني بعد ما تراجع حالة الطلب."
                : "نزّل ملف ZIP للمنصة اللي اخترتها وقت إنشاء الطلب."}
          </p>
          <div className="skill-result-job-card">
            <span className="skill-result-job-icon">
              <FileCode2 size={18} />
            </span>
            <span>
              <strong>معرّف الطلب</strong>
              <small dir="ltr">{jobId}</small>
            </span>
          </div>

          <div className="skill-result-package-list">
            {packages.map(({ target, runId, status }) => {
              const { title, icon: Icon } = targetInfo[target];
              const ready = status === "completed" && Boolean(runId);
              return (
                <article className="skill-result-package-card" key={target}>
                  <span className="skill-result-package-icon">
                    <Icon size={19} />
                  </span>
                  <span className="skill-result-package-copy">
                    <strong>{title}</strong>
                    <small>
                      {status === "completed"
                        ? "جاهزة للتنزيل"
                        : status === "failed"
                          ? "تعذر تجهيزها"
                          : "جاري تجهيز الملفات"}
                    </small>
                  </span>
                  <button
                    className={
                      ready ? "skill-result-primary-action" : "skill-result-download-disabled"
                    }
                    type="button"
                    disabled={!ready || downloading !== null}
                    onClick={() => runId && void handleDownload(target, runId)}
                    aria-label={`تنزيل حزمة ${title} بصيغة ZIP`}
                  >
                    {downloading === target ? (
                      <LoaderCircle size={16} className="job-progress-spinner" />
                    ) : (
                      <Download size={16} />
                    )}
                    <span>{downloading === target ? "جاري التنزيل…" : "تنزيل ZIP"}</span>
                  </button>
                  {ready && runId && (
                    <>
                      <Link
                        className="skill-result-secondary-action"
                        href={`/skills/${encodeURIComponent(runId)}/preview`}
                      >
                        معاينة الملفات
                      </Link>
                      <Link
                        className="skill-result-secondary-action"
                        href={`/skills/${encodeURIComponent(runId)}/install`}
                      >
                        تعليمات التثبيت
                      </Link>
                    </>
                  )}
                </article>
              );
            })}
          </div>
          {blocked ? <SafetyBlockPanel text={blocked} /> : null}
          {error && (
            <p className="skill-result-preview-note" role="alert">
              {error}
            </p>
          )}
          {loading && packages.length === 0 && (
            <p className="skill-result-preview-note" role="status">
              جاري قراءة نتيجة الطلب…
            </p>
          )}
          <div className="skill-result-actions">
            <Link
              className="skill-result-secondary-action"
              href={`/skills/${encodeURIComponent(jobId)}/review`}
            >
              مراجعة المواصفات
            </Link>
            <Link className="skill-result-secondary-action" href="/skills/new">
              إنشاء طلب جديد
            </Link>
          </div>
        </div>
      </section>
    </main>
  );
}
