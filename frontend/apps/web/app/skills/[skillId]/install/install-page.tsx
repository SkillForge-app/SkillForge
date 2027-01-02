"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ArrowLeft,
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
import LanguageToggle from "@/components/language-toggle";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine, type ApiErrorInfo } from "@/lib/api/errors";
import { downloadRunZip, runsApi, type InstallationGuide } from "@/lib/api/runs";
import { useI18n } from "@/lib/i18n/client";
import { platformLabel } from "@/lib/platforms";

const client = createApiClient();
const runs = runsApi(client);

/** A failed install-guide call, classified. */
class FailedLoad extends Error {
  constructor(readonly info: ApiErrorInfo) {
    super("install guide load failed");
  }
}

export default function InstallPage({ skillId }: { skillId: string }) {
  const router = useRouter();
  const { locale, t } = useI18n();
  const [guide, setGuide] = useState<InstallationGuide | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [copyStatus, setCopyStatus] = useState<"idle" | "copied" | "failed">("idle");
  // Failures are kept as what failed, not as text, so their message follows a language switch.
  const [loadFailure, setLoadError] = useState<ApiErrorInfo | null>(null);
  const [failure, setError] = useState<ApiErrorInfo | null>(null);
  const loadError = loadFailure ? errorLine(loadFailure, "load_install", { locale }) : "";
  const error = failure ? errorLine(failure, "download", { locale }) : "";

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
          throw new FailedLoad(classifyApiError(result.response, result.error));
        }
        if (active) setGuide(result.data);
      } catch (caught) {
        if (!active || (caught instanceof DOMException && caught.name === "AbortError")) return;
        setLoadError(caught instanceof FailedLoad ? caught.info : classifyThrown(caught));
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
    setError(null);
    try {
      await downloadRunZip(skillId);
    } catch (caught) {
      const info = classifyThrown(caught, "download");
      if (info.kind === "unauthorized") {
        clearAccessToken();
        router.replace("/auth/sign-in");
      } else {
        setError(info);
      }
    } finally {
      setDownloading(false);
    }
  }

  const platform = guide ? platformLabel(guide.target_platform) : null;

  return (
    <main className="skill-install-page" aria-busy={loading}>
      <header className="skill-install-topbar">
        <Link className="skill-install-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="skill-install-brand-mark">
            <Sparkles size={18} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="topbar-actions">
          <LanguageToggle />
          <Link
            className="skill-install-back"
            href={`/skills/${encodeURIComponent(skillId)}/preview`}
          >
            <ArrowLeft size={17} className="flip-rtl" /> {t("install.back")}
          </Link>
        </div>
      </header>

      <section className="skill-install-main" aria-labelledby="install-title">
        <div className="skill-install-eyebrow">
          <BookOpen size={15} /> {t("install.eyebrow")}
        </div>
        <div className="skill-install-heading-row">
          <div>
            <h1 id="install-title">{t("install.title")}</h1>
            <p>{platform ? t("install.lead", { platform }) : t("install.leadEmpty")}</p>
          </div>
          {platform && (
            <div className="skill-install-platform-picker" aria-label={t("install.platform")}>
              <span className="skill-install-platform-active">{platform}</span>
            </div>
          )}
        </div>

        {loading ? (
          <p className="skill-install-loading" role="status">
            <LoaderCircle size={17} className="job-progress-spinner" /> {t("install.loading")}
          </p>
        ) : loadError ? (
          <section className="skill-install-unavailable" role="alert">
            <span className="skill-install-unavailable-icon">
              <Info size={20} />
            </span>
            <div>
              <h2>{t("install.unavailable")}</h2>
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
                  <h2 id="install-destination-title">{t("install.destination")}</h2>
                  <p>{t("install.destinationNote")}</p>
                </div>
              </div>
              {guide.destination_path ? (
                <div className="skill-install-path-row">
                  <code dir="ltr">{guide.destination_path}</code>
                  <button type="button" onClick={() => void copyDestination()} aria-live="polite">
                    {copyStatus === "copied" ? <Check size={16} /> : <Clipboard size={16} />}
                    {copyStatus === "copied" ? t("install.copied") : t("install.copy")}
                  </button>
                </div>
              ) : (
                <p>{t("install.noDestination")}</p>
              )}
              {copyStatus === "failed" && (
                <p className="skill-install-copy-error" role="alert">
                  {t("install.copyFailed")}
                </p>
              )}
              {guide.command && (
                <div className="skill-install-command">
                  <span>
                    <Terminal size={15} /> {t("install.command")}
                  </span>
                  <code dir="ltr">{guide.command}</code>
                </div>
              )}
            </section>

            <section className="skill-install-steps" aria-labelledby="install-steps-title">
              <h2 id="install-steps-title">{t("install.steps")}</h2>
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
                <p>{t("install.noSteps")}</p>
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
                <ExternalLink size={16} /> {t("install.preview")}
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
                {t("install.download")}
              </button>
            </div>
          </>
        ) : null}
      </section>
    </main>
  );
}
