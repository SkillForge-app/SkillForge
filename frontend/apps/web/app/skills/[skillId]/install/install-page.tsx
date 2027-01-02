"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Check,
  Clipboard,
  Download,
  ExternalLink,
  Folder,
  Info,
  LoaderCircle,
  Sparkles,
  Terminal,
} from "lucide-react";
import AutoDir from "@/components/auto-dir";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine } from "@/lib/api/errors";
import { downloadRunZip, runsApi, type InstallationGuide } from "@/lib/api/runs";
import { platformLabel } from "@/lib/platforms";

const client = createApiClient();
const runs = runsApi(client);

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  back: "معاينة الحزمة",
  eyebrow: "تثبيت المهارة",
  title: "ثبّت المهارة في مشروعك",
  lead: (platform: string) => `تعليمات التثبيت لـ ${platform}.`,
  leadEmpty: "خطوات التثبيت الخاصة بالحزمة.",
  platform: "المنصة",
  loading: "جارٍ تحميل التعليمات…",
  unavailable: "تعذر تحميل تعليمات التثبيت",
  destination: "مجلد التثبيت",
  destinationNote: "انسخ المجلد ده وحط فيه ملفات الحزمة.",
  noDestination: "مفيش مسار تثبيت محدد للمنصة دي.",
  copy: "انسخ المسار",
  copied: "اتنسخ",
  copyFailed: "تعذر النسخ تلقائيًا. حدّد المسار وانسخه يدويًا.",
  command: "أمر التثبيت",
  steps: "الخطوات",
  noSteps: "لا توجد خطوات إضافية لهذه الحزمة.",
  preview: "معاينة الملفات",
  download: "تنزيل الحزمة",
};

/** An error whose message is already the text to show. */
class ShownError extends Error {}

export default function InstallPage({ skillId }: { skillId: string }) {
  const router = useRouter();
  const [guide, setGuide] = useState<InstallationGuide | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [copyStatus, setCopyStatus] = useState<"idle" | "copied" | "failed">("idle");
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    async function loadGuide() {
      try {
        const result = await runs.installation(skillId, controller.signal);
        if (!result.response.ok || result.error || !result.data) {
          if (result.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new ShownError(
            errorLine(classifyApiError(result.response, result.error), "load_install"),
          );
        }
        if (active) setGuide(result.data);
      } catch (caught) {
        if (!active || (caught instanceof DOMException && caught.name === "AbortError")) return;
        setLoadError(
          caught instanceof ShownError
            ? caught.message
            : errorLine(classifyThrown(caught), "load_install"),
        );
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadGuide();
    return () => {
      active = false;
      controller.abort();
    };
  }, [router, skillId]);

  async function copyDestination() {
    if (!guide?.destination_path) return;
    try {
      await navigator.clipboard.writeText(guide.destination_path);
      setCopyStatus("copied");
    } catch {
      setCopyStatus("failed");
    }
  }

  async function downloadPackage() {
    setDownloading(true);
    setError("");
    try {
      await downloadRunZip(skillId);
    } catch (caught) {
      const info = classifyThrown(caught, "download");
      if (info.kind === "unauthorized") {
        clearAccessToken();
        router.replace("/auth/sign-in");
      } else {
        setError(errorLine(info, "download"));
      }
    } finally {
      setDownloading(false);
    }
  }

  const platform = guide ? platformLabel(guide.target_platform) : null;

  return (
    <main className="skill-install-page" dir="rtl" aria-busy={loading}>
      <header className="skill-install-topbar">
        <Link className="skill-install-brand" href="/" aria-label={text.home}>
          <span className="skill-install-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link
          className="skill-install-back"
          href={`/skills/${encodeURIComponent(skillId)}/preview`}
        >
          <ArrowRight size={17} /> {text.back}
        </Link>
      </header>

      <section className="skill-install-main" aria-labelledby="install-title">
        <div className="skill-install-eyebrow">
          <BookOpen size={15} /> {text.eyebrow}
        </div>
        <div className="skill-install-heading-row">
          <div>
            <h1 id="install-title">{text.title}</h1>
            <p>{platform ? text.lead(platform) : text.leadEmpty}</p>
          </div>
          {platform && (
            <div className="skill-install-platform-picker" aria-label={text.platform}>
              <span className="skill-install-platform-active">{platform}</span>
            </div>
          )}
        </div>

        {loading ? (
          <p className="skill-install-loading" role="status">
            <LoaderCircle size={17} className="job-progress-spinner" /> {text.loading}
          </p>
        ) : loadError ? (
          <section className="skill-install-unavailable" role="alert">
            <span className="skill-install-unavailable-icon">
              <Info size={20} />
            </span>
            <div>
              <h2>{text.unavailable}</h2>
              <p>{loadError}</p>
            </div>
          </section>
        ) : guide ? (
          <>
            <section
              className="skill-install-destination"
              aria-labelledby="install-destination-title"
            >
              <div className="skill-install-section-heading">
                <span className="skill-install-section-icon">
                  <Folder size={18} />
                </span>
                <div>
                  <h2 id="install-destination-title">{text.destination}</h2>
                  <p>{text.destinationNote}</p>
                </div>
              </div>
              {guide.destination_path ? (
                <div className="skill-install-path-row">
                  <code dir="ltr">{guide.destination_path}</code>
                  <button type="button" onClick={() => void copyDestination()} aria-live="polite">
                    {copyStatus === "copied" ? <Check size={16} /> : <Clipboard size={16} />}
                    {copyStatus === "copied" ? text.copied : text.copy}
                  </button>
                </div>
              ) : (
                <p>{text.noDestination}</p>
              )}
              {copyStatus === "failed" && (
                <p className="skill-install-copy-error" role="alert">
                  {text.copyFailed}
                </p>
              )}
              {guide.command && (
                <div className="skill-install-command">
                  <span>
                    <Terminal size={15} /> {text.command}
                  </span>
                  <code dir="ltr">{guide.command}</code>
                </div>
              )}
            </section>

            <section className="skill-install-steps" aria-labelledby="install-steps-title">
              <h2 id="install-steps-title">{text.steps}</h2>
              {guide.steps.length ? (
                <ol>
                  {guide.steps.map((step, index) => (
                    <li key={`${index}-${step}`}>
                      <span>{index + 1}</span>
                      <AutoDir as="p">{step}</AutoDir>
                    </li>
                  ))}
                </ol>
              ) : (
                <p>{text.noSteps}</p>
              )}
            </section>

            {error && (
              <p className="skill-install-copy-error" role="alert">
                {error}
              </p>
            )}
            <div className="skill-install-actions">
              <Link
                className="skill-install-secondary-action"
                href={`/skills/${encodeURIComponent(skillId)}/preview`}
              >
                <ExternalLink size={16} /> {text.preview}
              </Link>
              <button
                className="skill-install-primary-action"
                type="button"
                disabled={downloading}
                aria-busy={downloading}
                onClick={() => void downloadPackage()}
              >
                {downloading ? (
                  <LoaderCircle size={16} className="job-progress-spinner" />
                ) : (
                  <Download size={16} />
                )}
                {text.download}
              </button>
            </div>
          </>
        ) : null}
      </section>
    </main>
  );
}
