"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ArrowLeft,
  Braces,
  Download,
  FileCode2,
  FileText,
  FolderOpen,
  Info,
  LoaderCircle,
  Sparkles,
} from "lucide-react";
import LanguageToggle from "@/components/language-toggle";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine, type ApiErrorInfo } from "@/lib/api/errors";
import { downloadRunZip, runsApi, type PackagePreview } from "@/lib/api/runs";
import { platformLabel } from "@/lib/platforms";
import { useI18n } from "@/lib/i18n/client";
import { findDesignRunForCompilationRun } from "@/lib/skill-session";

const client = createApiClient();
const runs = runsApi(client);

/** A failed preview call, classified. */
class FailedLoad extends Error {
  constructor(readonly info: ApiErrorInfo) {
    super("preview load failed");
  }
}

export default function SkillPackagePreview({ skillId }: { skillId: string }) {
  const router = useRouter();
  const { locale, t, plural } = useI18n();
  const [preview, setPreview] = useState<PackagePreview | null>(null);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  // Failures are kept as what failed, not as text, so their message follows a language switch.
  const [loadFailure, setLoadError] = useState<ApiErrorInfo | null>(null);
  const [failure, setError] = useState<ApiErrorInfo | null>(null);
  const loadError = loadFailure ? errorLine(loadFailure, "load_preview", { locale }) : "";
  const error = failure ? errorLine(failure, "download", { locale }) : "";
  // The route id is a compilation run; the result page needs its design run.
  const [designRunId, setDesignRunId] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    async function loadPreview() {
      try {
        const result = await runs.preview(skillId, controller.signal);
        if (!result.response.ok || result.error || !result.data) {
          if (result.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new FailedLoad(classifyApiError(result.response, result.error));
        }
        if (active) setPreview(result.data);
      } catch (caught) {
        if (!active || (caught instanceof DOMException && caught.name === "AbortError")) return;
        setLoadError(caught instanceof FailedLoad ? caught.info : classifyThrown(caught));
      } finally {
        if (active) {
          setLoading(false);
          setDesignRunId(findDesignRunForCompilationRun(skillId));
        }
      }
    }

    void loadPreview();
    return () => {
      active = false;
      controller.abort();
    };
  }, [router, skillId]);

  const selectedFile =
    preview?.files.find((file) => file.path === selectedPath) ?? preview?.files[0];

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

  const platform = preview ? platformLabel(preview.target_platform) : null;

  return (
    <main className="package-preview-page" aria-busy={loading}>
      <header className="package-preview-topbar">
        <Link className="package-preview-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="package-preview-brand-mark">
            <Sparkles size={18} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="topbar-actions">
          <LanguageToggle />
          <Link
            className="package-preview-back"
            href={
              designRunId ? `/skills/jobs/${encodeURIComponent(designRunId)}/result` : "/my/skills"
            }
          >
            <ArrowLeft size={17} className="flip-rtl" />{" "}
            {designRunId ? t("preview.backToResult") : t("preview.backToMySkills")}
          </Link>
        </div>
      </header>

      <section className="package-preview-main" aria-labelledby="package-preview-title">
        <div className="package-preview-heading">
          <div>
            <span className="package-preview-eyebrow">{t("preview.eyebrow")}</span>
            <h1 id="package-preview-title">{t("preview.title")}</h1>
            <p>
              {preview && platform
                ? t("preview.lead", {
                    files: plural("preview.fileCount", preview.file_count),
                    platform,
                  })
                : t("preview.leadEmpty")}
            </p>
          </div>
          <div className="package-platform-picker" role="group" aria-label={t("preview.platform")}>
            <span className="package-platform-active">
              {preview?.target_platform === "codex" ? <Braces size={15} /> : <Sparkles size={15} />}
              {platform ?? "—"}
            </span>
          </div>
        </div>

        {loading ? (
          <p className="package-preview-loading" role="status">
            <LoaderCircle size={17} className="job-progress-spinner" /> {t("preview.loading")}
          </p>
        ) : loadError ? (
          <p className="package-preview-error" role="alert">
            {loadError}
          </p>
        ) : preview && selectedFile ? (
          <div className="package-preview-layout">
            <aside className="package-file-sidebar" aria-label={t("preview.files")}>
              <div className="package-file-sidebar-heading">
                <FolderOpen size={16} /> {t("preview.files")}
              </div>
              <nav aria-label={t("preview.pickFile")}>
                {preview.files.map((file) => (
                  <button
                    key={file.path}
                    type="button"
                    className={`package-file-item ${selectedFile.path === file.path ? "package-file-selected" : ""}`}
                    aria-current={selectedFile.path === file.path ? "page" : undefined}
                    onClick={() => setSelectedPath(file.path)}
                  >
                    {file.path.toLowerCase().endsWith(".md") ? (
                      <FileText size={15} />
                    ) : (
                      <FileCode2 size={15} />
                    )}
                    <span dir="ltr">{file.path}</span>
                  </button>
                ))}
              </nav>
            </aside>

            <section className="package-file-viewer" aria-label={t("preview.viewer")}>
              <div className="package-file-toolbar">
                <strong dir="ltr">{selectedFile.path}</strong>
                <span>{plural("preview.bytes", selectedFile.size_bytes)}</span>
              </div>
              {selectedFile.content === null ? (
                <div className="package-file-content">
                  <Info size={20} />
                  <p>{t("preview.noContent")}</p>
                </div>
              ) : (
                <div className="package-file-content package-file-content-raw">
                  <pre dir="ltr">
                    <code>{selectedFile.content}</code>
                  </pre>
                </div>
              )}
            </section>
          </div>
        ) : (
          <p className="package-preview-error" role="status">
            {t("preview.empty")}
          </p>
        )}

        {error && (
          <p className="package-preview-error" role="alert">
            {error}
          </p>
        )}
        <div className="package-preview-footer">
          <p>
            {t("preview.checksum")} <strong dir="ltr">{selectedFile?.checksum ?? "—"}</strong>
          </p>
          <div>
            <Link
              className="package-install-button"
              href={`/skills/${encodeURIComponent(skillId)}/install`}
            >
              {t("preview.install")}
            </Link>
            <button
              className="package-download-button"
              type="button"
              disabled={!preview || downloading}
              aria-busy={downloading}
              onClick={() => void downloadPackage()}
            >
              {downloading ? (
                <LoaderCircle size={16} className="job-progress-spinner" />
              ) : (
                <Download size={16} />
              )}
              {t("preview.download")}
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
