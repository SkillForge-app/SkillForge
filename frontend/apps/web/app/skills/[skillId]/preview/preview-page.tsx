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
import { downloadRunZip, runsApi, type PackagePreview } from "@/lib/api/runs";

const client = createApiClient();
const runs = runsApi(client);

export default function SkillPackagePreview({ skillId }: { skillId: string }) {
  const router = useRouter();
  const [preview, setPreview] = useState<PackagePreview | null>(null);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");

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
          throw new Error(
            result.response.status === 409
              ? "Ø§Ù„Ù…Ø¹Ø§ÙŠÙ†Ø© ØºÙŠØ± Ù…ØªØ§Ø­Ø© Ù„Ù‡Ø°Ù‡ Ø§Ù„Ø­Ø²Ù…Ø©."
              : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ù…Ù„ÙØ§Øª Ø§Ù„Ø­Ø²Ù…Ø©.",
          );
        }
        if (active) setPreview(result.data);
      } catch (loadError) {
        if (!active || (loadError instanceof DOMException && loadError.name === "AbortError"))
          return;
        setError(loadError instanceof Error ? loadError.message : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ù…Ù„ÙØ§Øª Ø§Ù„Ø­Ø²Ù…Ø©.");
      } finally {
        if (active) setLoading(false);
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
    } catch (downloadError) {
      const message = downloadError instanceof Error ? downloadError.message : "ØªØ¹Ø°Ø± ØªÙ†Ø²ÙŠÙ„ Ø§Ù„Ø­Ø²Ù…Ø©.";
      if (message.includes("(401)")) {
        clearAccessToken();
        router.replace("/auth/sign-in");
      } else {
        setError(message);
      }
    } finally {
      setDownloading(false);
    }
  }

  return (
    <main className="package-preview-page" dir="rtl" aria-busy={loading}>
      <header className="package-preview-topbar">
        <Link className="package-preview-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="package-preview-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link
          className="package-preview-back"
          href={`/skills/jobs/${encodeURIComponent(skillId)}/result`}
        >
          <ArrowRight size={17} /> Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ù†ØªÙŠØ¬Ø©
        </Link>
      </header>

      <section className="package-preview-main" aria-labelledby="package-preview-title">
        <div className="package-preview-heading">
          <div>
            <span className="package-preview-eyebrow">Ù…Ø¹Ø§ÙŠÙ†Ø© Ù…Ù„ÙØ§Øª Ø§Ù„Ù…Ù‡Ø§Ø±Ø©</span>
            <h1 id="package-preview-title">Ù…Ù„ÙØ§Øª Ø§Ù„Ø­Ø²Ù…Ø© Ø§Ù„Ø¬Ø§Ù‡Ø²Ø©</h1>
            <p>
              {preview
                ? `${preview.file_count} Ù…Ù„ÙØ§Øª Â· ${preview.target_platform}`
                : "Ø±Ø§Ø¬Ø¹ Ù…Ø­ØªÙˆÙŠØ§Øª Ø§Ù„Ø­Ø²Ù…Ø© Ù‚Ø¨Ù„ Ø§Ù„ØªÙ†Ø²ÙŠÙ„."}
            </p>
          </div>
          <div className="package-platform-picker" role="group" aria-label="Ø§Ù„Ù…Ù†ØµØ©">
            <span className="package-platform-active">
              {preview?.target_platform === "codex" ? <Braces size={15} /> : <Sparkles size={15} />}
              {preview?.target_platform ?? "â€”"}
            </span>
          </div>
        </div>

        {loading ? (
          <p className="package-preview-loading" role="status">
            <LoaderCircle size={17} className="job-progress-spinner" /> Ø¬Ø§Ø±Ù ØªØ­Ù…ÙŠÙ„ Ù…Ù„ÙØ§Øª Ø§Ù„Ø­Ø²Ù…Ø©â€¦
          </p>
        ) : error && !preview ? (
          <p className="package-preview-error" role="alert">
            {error}
          </p>
        ) : preview && selectedFile ? (
          <div className="package-preview-layout">
            <aside className="package-file-sidebar" aria-label="Ù…Ù„ÙØ§Øª Ø§Ù„Ø­Ø²Ù…Ø©">
              <div className="package-file-sidebar-heading">
                <FolderOpen size={16} /> Ù…Ù„ÙØ§Øª Ø§Ù„Ø­Ø²Ù…Ø©
              </div>
              <nav aria-label="Ø§Ø®ØªÙŠØ§Ø± Ù…Ù„Ù">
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

            <section className="package-file-viewer" aria-label="Ù…Ø­ØªÙˆÙ‰ Ø§Ù„Ù…Ù„Ù Ø§Ù„Ù…Ø­Ø¯Ø¯">
              <div className="package-file-toolbar">
                <strong dir="ltr">{selectedFile.path}</strong>
                <span>{selectedFile.size_bytes} bytes</span>
              </div>
              {selectedFile.content === null ? (
                <div className="package-file-content">
                  <Info size={20} />
                  <p>Ù…Ø­ØªÙˆÙ‰ Ù‡Ø°Ø§ Ø§Ù„Ù…Ù„Ù ØºÙŠØ± Ù…ØªØ§Ø­ Ù„Ù„Ù…Ø¹Ø§ÙŠÙ†Ø©. ØªÙ‚Ø¯Ø± ØªÙ†Ø²Ù‘Ù„ Ø§Ù„Ø­Ø²Ù…Ø© Ù„Ø¹Ø±Ø¶Ù‡.</p>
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
            Ø§Ù„Ø­Ø²Ù…Ø© Ù„Ø§ ØªØ­ØªÙˆÙŠ Ù…Ù„ÙØ§Øª Ù„Ù„Ù…Ø¹Ø§ÙŠÙ†Ø©.
          </p>
        )}

        {error && preview && (
          <p className="package-preview-error" role="alert">
            {error}
          </p>
        )}
        <div className="package-preview-footer">
          <p>
            Checksum: <strong dir="ltr">{selectedFile?.checksum ?? "â€”"}</strong>
          </p>
          <div>
            <Link
              className="package-install-button"
              href={`/skills/${encodeURIComponent(skillId)}/install`}
            >
              ØªØ¹Ù„ÙŠÙ…Ø§Øª Ø§Ù„ØªØ«Ø¨ÙŠØª
            </Link>
            <button
              className="package-download-button"
              type="button"
              disabled={!preview || downloading}
              onClick={() => void downloadPackage()}
            >
              {downloading ? (
                <LoaderCircle size={16} className="job-progress-spinner" />
              ) : (
                <Download size={16} />
              )}
              ØªÙ†Ø²ÙŠÙ„ ZIP
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
