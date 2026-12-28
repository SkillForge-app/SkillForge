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
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi } from "@/lib/api/design-runs";
import { downloadRunZip, runsApi } from "@/lib/api/runs";
import type { components } from "@/lib/api/schema";

type TargetPlatform = components["schemas"]["RunCreate"]["target_platform"];
type CompilationStatus = components["schemas"]["RunResponse"]["status"];
type PackageState = {
  target: TargetPlatform;
  runId: string | null;
  status: CompilationStatus | "starting";
};

const targetsKey = (designRunId: string) => `skillforge_design_targets:${designRunId}`;
const compilationRunsKey = (designRunId: string) => `skillforge_compilation_runs:${designRunId}`;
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

function readReviewedSpecVersion(designRunId: string): string | null {
  try {
    return window.sessionStorage.getItem(`skillforge_reviewed_spec_version:${designRunId}`);
  } catch {
    return null;
  }
}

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
          throw new Error("Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø­Ù…Ù‘Ù„ Ù†ØªÙŠØ¬Ø© Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©.");
        }

        const designRun = designResult.data;
        if (designRun.status === "needs_input") {
          router.replace(`/skills/requests/${encodeURIComponent(jobId)}/questions`);
          return;
        }
        if (designRun.status !== "completed" || !designRun.spec_version_id) {
          throw new Error("Ø§Ù„Ø·Ù„Ø¨ Ù„Ø³Ù‡ Ù…Ø§ Ø§ÙƒØªÙ…Ù„Ø´ Ø£Ùˆ Ù…ÙÙŠØ´ Ù†Ø³Ø®Ø© Ø¬Ø§Ù‡Ø²Ø© Ù„Ù„Ø¨Ù†Ø§Ø¡.");
        }

        const targets = readTargets(jobId);
        const specVersionId = readReviewedSpecVersion(jobId) ?? designRun.spec_version_id;
        if (!specVersionId)
          throw new Error("Ã™â€¦Ã™ÂÃ™Å Ã˜Â´ Ã™â€ Ã˜Â³Ã˜Â®Ã˜Â© Ã™â€¦Ã™Ë†Ã˜Â§Ã˜ÂµÃ™ÂÃ˜Â§Ã˜Âª Ã˜Â¬Ã˜Â§Ã™â€¡Ã˜Â²Ã˜Â© Ã™â€žÃ™â€žÃ˜Â¨Ã™â€ Ã˜Â§Ã˜Â¡.");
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
            throw new Error(`Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø¬Ù‡Ù‘Ø² Ø­Ø²Ù…Ø© ${targetInfo[target].title}.`);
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
                  throw new Error("Ø§Ù†ØªÙ‡Øª Ø¬Ù„Ø³Ø© ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„. Ø³Ø¬Ù‘Ù„ Ø§Ù„Ø¯Ø®ÙˆÙ„ ÙˆØ­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰.");
                }
                throw new Error(`Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†ØªØ­Ù‚Ù‚ Ù…Ù† Ø­Ø²Ù…Ø© ${targetInfo[target].title}.`);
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
        if (active) setError("ØªØ¬Ù‡ÙŠØ² Ø§Ù„Ù…Ù„ÙØ§Øª Ø¨ÙŠØ§Ø®Ø¯ ÙˆÙ‚Øª Ø£Ø·ÙˆÙ„ Ù…Ù† Ø§Ù„Ù…Ø¹ØªØ§Ø¯. Ø§Ø±Ø¬Ø¹ Ù„Ù„ØµÙØ­Ø© Ø¨Ø¹Ø¯ Ø´ÙˆÙŠØ©.");
      } catch (loadError) {
        if (!active || (loadError instanceof DOMException && loadError.name === "AbortError"))
          return;
        setError(loadError instanceof Error ? loadError.message : "Ø­ØµÙ„Øª Ù…Ø´ÙƒÙ„Ø© ÙˆØ¥Ø­Ù†Ø§ Ø¨Ù†Ø¬Ù‡Ù‘Ø² Ø§Ù„Ø­Ø²Ù….");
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
      const message =
        downloadError instanceof Error ? downloadError.message : "Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ù†Ø²Ù‘Ù„ Ø§Ù„Ø­Ø²Ù…Ø©.";
      if (message.includes("(401)")) {
        clearAccessToken();
        router.replace("/auth/sign-in");
      } else {
        setError(message);
      }
    } finally {
      setDownloading(null);
    }
  }

  const allFailed = packages.length > 0 && packages.every((item) => item.status === "failed");

  return (
    <main className="skill-result-page" dir="rtl">
      <header className="skill-result-topbar">
        <Link className="skill-result-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="skill-result-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="skill-result-back" href={`/skills/jobs/${encodeURIComponent(jobId)}`}>
          <ArrowRight size={17} />
          <span>Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„ØªÙ‚Ø¯Ù…</span>
        </Link>
      </header>

      <section className="skill-result-main" aria-live="polite" aria-busy={loading}>
        <div className="skill-result-state">
          <div
            className={`skill-result-status-icon ${allFailed ? "skill-result-status-failed" : loading ? "skill-result-status-pending" : "skill-result-status-ready"}`}
          >
            {allFailed ? (
              <AlertCircle size={23} />
            ) : loading ? (
              <LoaderCircle size={23} />
            ) : (
              <Check size={23} />
            )}
          </div>
          <span className="skill-result-eyebrow">Ø·Ù„Ø¨ Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©</span>
          <h1>
            {allFailed ? "Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø¬Ù‡Ù‘Ø² Ø§Ù„Ø­Ø²Ù…" : loading ? "Ø¨Ù†Ø¬Ù‡Ù‘Ø² Ø­Ø²Ù… Ø§Ù„Ù…Ù‡Ø§Ø±Ø©" : "Ø§Ù„Ø­Ø²Ù… Ø¬Ø§Ù‡Ø²Ø©"}
          </h1>
          <p className="skill-result-description">
            {loading
              ? "Ø¨Ù†Ø­ÙˆÙ‘Ù„ Ù†Ø³Ø®Ø© Ø§Ù„Ù…Ù‡Ø§Ø±Ø© Ø¥Ù„Ù‰ Ù…Ù„ÙØ§Øª Ù‚Ø§Ø¨Ù„Ø© Ù„Ù„ØªÙ†Ø²ÙŠÙ„. ØªÙ‚Ø¯Ø± ØªØ³ÙŠØ¨ Ø§Ù„ØµÙØ­Ø© ÙˆØªØ±Ø¬Ø¹ Ù„Ù‡Ø§."
              : allFailed
                ? "Ø­ØµÙ„Øª Ù…Ø´ÙƒÙ„Ø© Ø£Ø«Ù†Ø§Ø¡ Ø§Ù„Ø¨Ù†Ø§Ø¡. Ø¬Ø±Ù‘Ø¨ ØªØ§Ù†ÙŠ Ø¨Ø¹Ø¯ Ù…Ø§ ØªØ±Ø§Ø¬Ø¹ Ø­Ø§Ù„Ø© Ø§Ù„Ø·Ù„Ø¨."
                : "Ù†Ø²Ù‘Ù„ Ù…Ù„Ù ZIP Ù„Ù„Ù…Ù†ØµØ© Ø§Ù„Ù„ÙŠ Ø§Ø®ØªØ±ØªÙ‡Ø§ ÙˆÙ‚Øª Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ø·Ù„Ø¨."}
          </p>
          <div className="skill-result-job-card">
            <span className="skill-result-job-icon">
              <FileCode2 size={18} />
            </span>
            <span>
              <strong>Ù…Ø¹Ø±Ù‘Ù Ø§Ù„Ø·Ù„Ø¨</strong>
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
                        ? "Ø¬Ø§Ù‡Ø²Ø© Ù„Ù„ØªÙ†Ø²ÙŠÙ„"
                        : status === "failed"
                          ? "ØªØ¹Ø°Ø± ØªØ¬Ù‡ÙŠØ²Ù‡Ø§"
                          : "Ø¬Ø§Ø±ÙŠ ØªØ¬Ù‡ÙŠØ² Ø§Ù„Ù…Ù„ÙØ§Øª"}
                    </small>
                  </span>
                  <button
                    className={
                      ready ? "skill-result-primary-action" : "skill-result-download-disabled"
                    }
                    type="button"
                    disabled={!ready || downloading !== null}
                    onClick={() => runId && void handleDownload(target, runId)}
                    aria-label={`ØªÙ†Ø²ÙŠÙ„ Ø­Ø²Ù…Ø© ${title} Ø¨ØµÙŠØºØ© ZIP`}
                  >
                    {downloading === target ? (
                      <LoaderCircle size={16} className="job-progress-spinner" />
                    ) : (
                      <Download size={16} />
                    )}
                    <span>{downloading === target ? "Ø¬Ø§Ø±ÙŠ Ø§Ù„ØªÙ†Ø²ÙŠÙ„â€¦" : "ØªÙ†Ø²ÙŠÙ„ ZIP"}</span>
                  </button>
                  {ready && runId && (
                    <>
                      <Link
                        className="skill-result-secondary-action"
                        href={`/skills/${encodeURIComponent(runId)}/preview`}
                      >
                        Ù…Ø¹Ø§ÙŠÙ†Ø© Ø§Ù„Ù…Ù„ÙØ§Øª
                      </Link>
                      <Link
                        className="skill-result-secondary-action"
                        href={`/skills/${encodeURIComponent(runId)}/install`}
                      >
                        ØªØ¹Ù„ÙŠÙ…Ø§Øª Ø§Ù„ØªØ«Ø¨ÙŠØª
                      </Link>
                    </>
                  )}
                </article>
              );
            })}
          </div>
          {error && (
            <p className="skill-result-preview-note" role="alert">
              {error}
            </p>
          )}
          {loading && packages.length === 0 && (
            <p className="skill-result-preview-note" role="status">
              Ø¬Ø§Ø±ÙŠ Ù‚Ø±Ø§Ø¡Ø© Ù†ØªÙŠØ¬Ø© Ø§Ù„Ø·Ù„Ø¨â€¦
            </p>
          )}
          <div className="skill-result-actions">
            <Link
              className="skill-result-secondary-action"
              href={`/skills/${encodeURIComponent(jobId)}/review`}
            >
              Ù…Ø±Ø§Ø¬Ø¹Ø© Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª
            </Link>
            <Link className="skill-result-secondary-action" href="/skills/new">
              Ø¥Ù†Ø´Ø§Ø¡ Ø·Ù„Ø¨ Ø¬Ø¯ÙŠØ¯
            </Link>
          </div>
        </div>
      </section>
    </main>
  );
}
