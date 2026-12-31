"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  Braces,
  Download,
  FileCode2,
  FileText,
  FolderOpen,
  Info,
  LoaderCircle,
  Sparkles,
} from "lucide-react";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine } from "@/lib/api/errors";
import { downloadRunZip, runsApi, type PackagePreview } from "@/lib/api/runs";
import { platformLabel } from "@/lib/platforms";
import { findDesignRunForCompilationRun } from "@/lib/skill-session";

const client = createApiClient();
const runs = runsApi(client);

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  backToResult: "العودة للنتيجة",
  backToMySkills: "مهاراتي",
  eyebrow: "معاينة ملفات المهارة",
  title: "ملفات الحزمة الجاهزة",
  leadEmpty: "راجع محتويات الحزمة قبل التنزيل.",
  lead: (count: number, platform: string) =>
    `${count === 1 ? "ملف واحد" : `${count} ملفات`} · ${platform}`,
  platform: "المنصة",
  loading: "جارٍ تحميل ملفات الحزمة…",
  files: "ملفات الحزمة",
  pickFile: "اختيار ملف",
  viewer: "محتوى الملف المحدد",
  bytes: (size: number) => `${size} بايت`,
  noContent: "محتوى هذا الملف غير متاح للمعاينة. تقدر تنزّل الحزمة لعرضه.",
  empty: "الحزمة لا تحتوي ملفات للمعاينة.",
  checksum: "Checksum:",
  install: "تعليمات التثبيت",
  download: "تنزيل ZIP",
};

/** An error whose message is already the text to show. */
class ShownError extends Error {}

export default function SkillPackagePreview({ skillId }: { skillId: string }) {
  const router = useRouter();
  const [preview, setPreview] = useState<PackagePreview | null>(null);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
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
          throw new ShownError(
            errorLine(classifyApiError(result.response, result.error), "load_preview"),
          );
        }
        if (active) setPreview(result.data);
      } catch (caught) {
        if (!active || (caught instanceof DOMException && caught.name === "AbortError")) return;
        setLoadError(
          caught instanceof ShownError
            ? caught.message
            : errorLine(classifyThrown(caught), "load_preview"),
        );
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

  const platform = preview ? platformLabel(preview.target_platform) : null;

  return (
    <main className="package-preview-page" dir="rtl" aria-busy={loading}>
      <header className="package-preview-topbar">
        <Link className="package-preview-brand" href="/" aria-label={text.home}>
          <span className="package-preview-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link
          className="package-preview-back"
          href={
            designRunId ? `/skills/jobs/${encodeURIComponent(designRunId)}/result` : "/my/skills"
          }
        >
          <ArrowRight size={17} /> {designRunId ? text.backToResult : text.backToMySkills}
        </Link>
      </header>

      <section className="package-preview-main" aria-labelledby="package-preview-title">
        <div className="package-preview-heading">
          <div>
            <span className="package-preview-eyebrow">{text.eyebrow}</span>
            <h1 id="package-preview-title">{text.title}</h1>
            <p>{preview && platform ? text.lead(preview.file_count, platform) : text.leadEmpty}</p>
          </div>
          <div className="package-platform-picker" role="group" aria-label={text.platform}>
            <span className="package-platform-active">
              {preview?.target_platform === "codex" ? <Braces size={15} /> : <Sparkles size={15} />}
              {platform ?? "—"}
            </span>
          </div>
        </div>

        {loading ? (
          <p className="package-preview-loading" role="status">
            <LoaderCircle size={17} className="job-progress-spinner" /> {text.loading}
          </p>
        ) : loadError ? (
          <p className="package-preview-error" role="alert">
            {loadError}
          </p>
        ) : preview && selectedFile ? (
          <div className="package-preview-layout">
            <aside className="package-file-sidebar" aria-label={text.files}>
              <div className="package-file-sidebar-heading">
                <FolderOpen size={16} /> {text.files}
              </div>
              <nav aria-label={text.pickFile}>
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

            <section className="package-file-viewer" aria-label={text.viewer}>
              <div className="package-file-toolbar">
                <strong dir="ltr">{selectedFile.path}</strong>
                <span>{text.bytes(selectedFile.size_bytes)}</span>
              </div>
              {selectedFile.content === null ? (
                <div className="package-file-content">
                  <Info size={20} />
                  <p>{text.noContent}</p>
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
            {text.empty}
          </p>
        )}

        {error && (
          <p className="package-preview-error" role="alert">
            {error}
          </p>
        )}
        <div className="package-preview-footer">
          <p>
            {text.checksum} <strong dir="ltr">{selectedFile?.checksum ?? "—"}</strong>
          </p>
          <div>
            <Link
              className="package-install-button"
              href={`/skills/${encodeURIComponent(skillId)}/install`}
            >
              {text.install}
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
              {text.download}
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
