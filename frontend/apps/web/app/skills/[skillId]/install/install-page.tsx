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
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { downloadRunZip, runsApi, type InstallationGuide } from "@/lib/api/runs";

const client = createApiClient();
const runs = runsApi(client);

export default function InstallPage({ skillId }: { skillId: string }) {
  const router = useRouter();
  const [guide, setGuide] = useState<InstallationGuide | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [copyStatus, setCopyStatus] = useState<"idle" | "copied" | "failed">("idle");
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
          throw new Error(
            result.response.status === 409
              ? "ØªØ¹Ù„ÙŠÙ…Ø§Øª Ø§Ù„ØªØ«Ø¨ÙŠØª ØºÙŠØ± Ù…ØªØ§Ø­Ø© Ù„Ù‡Ø°Ù‡ Ø§Ù„Ø­Ø²Ù…Ø©."
              : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ ØªØ¹Ù„ÙŠÙ…Ø§Øª Ø§Ù„ØªØ«Ø¨ÙŠØª.",
          );
        }
        if (active) setGuide(result.data);
      } catch (loadError) {
        if (!active || (loadError instanceof DOMException && loadError.name === "AbortError"))
          return;
        setError(loadError instanceof Error ? loadError.message : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ ØªØ¹Ù„ÙŠÙ…Ø§Øª Ø§Ù„ØªØ«Ø¨ÙŠØª.");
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
    <main className="skill-install-page" dir="rtl" aria-busy={loading}>
      <header className="skill-install-topbar">
        <Link className="skill-install-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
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
          <ArrowRight size={17} /> Ù…Ø¹Ø§ÙŠÙ†Ø© Ø§Ù„Ø­Ø²Ù…Ø©
        </Link>
      </header>

      <section className="skill-install-main" aria-labelledby="install-title">
        <div className="skill-install-eyebrow">
          <BookOpen size={15} /> ØªØ«Ø¨ÙŠØª Ø§Ù„Ù…Ù‡Ø§Ø±Ø©
        </div>
        <div className="skill-install-heading-row">
          <div>
            <h1 id="install-title">Ø«Ø¨Ù‘Øª Ø§Ù„Ù…Ù‡Ø§Ø±Ø© ÙÙŠ Ù…Ø´Ø±ÙˆØ¹Ùƒ</h1>
            <p>
              {guide
                ? `ØªØ¹Ù„ÙŠÙ…Ø§Øª ${guide.target_platform} Ù…Ù† Ø§Ù„Ù€Backend.`
                : "Ø®Ø·ÙˆØ§Øª Ø§Ù„ØªØ«Ø¨ÙŠØª Ø§Ù„Ø®Ø§ØµØ© Ø¨Ø§Ù„Ø­Ø²Ù…Ø©."}
            </p>
          </div>
          {guide && (
            <div className="skill-install-platform-picker" aria-label="Ø§Ù„Ù…Ù†ØµØ©">
              <span className="skill-install-platform-active">{guide.target_platform}</span>
            </div>
          )}
        </div>

        {loading ? (
          <p className="skill-install-loading" role="status">
            <LoaderCircle size={17} className="job-progress-spinner" /> Ø¬Ø§Ø±Ù ØªØ­Ù…ÙŠÙ„ Ø§Ù„ØªØ¹Ù„ÙŠÙ…Ø§Øªâ€¦
          </p>
        ) : error && !guide ? (
          <section className="skill-install-unavailable" role="alert">
            <span className="skill-install-unavailable-icon">
              <Info size={20} />
            </span>
            <div>
              <h2>ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ ØªØ¹Ù„ÙŠÙ…Ø§Øª Ø§Ù„ØªØ«Ø¨ÙŠØª</h2>
              <p>{error}</p>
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
                  <h2 id="install-destination-title">Ù…Ø¬Ù„Ø¯ Ø§Ù„ØªØ«Ø¨ÙŠØª</h2>
                  <p>Ø§Ù„Ù…Ø³Ø§Ø± Ø¬Ø§ÙŠ Ù…Ù† ØªØ¹Ù„ÙŠÙ…Ø§Øª Ø§Ù„Ù€Backend.</p>
                </div>
              </div>
              {guide.destination_path ? (
                <div className="skill-install-path-row">
                  <code dir="ltr">{guide.destination_path}</code>
                  <button type="button" onClick={() => void copyDestination()} aria-live="polite">
                    {copyStatus === "copied" ? <Check size={16} /> : <Clipboard size={16} />}
                    {copyStatus === "copied" ? "Ø§ØªÙ†Ø³Ø®" : "Ø§Ù†Ø³Ø® Ø§Ù„Ù…Ø³Ø§Ø±"}
                  </button>
                </div>
              ) : (
                <p>Ø§Ù„Ù€Backend Ù„Ù… ÙŠØ­Ø¯Ø¯ Ù…Ø³Ø§Ø± ØªØ«Ø¨ÙŠØª Ù„Ù‡Ø°Ù‡ Ø§Ù„Ù…Ù†ØµØ©.</p>
              )}
              {copyStatus === "failed" && (
                <p className="skill-install-copy-error" role="alert">
                  ØªØ¹Ø°Ø± Ø§Ù„Ù†Ø³Ø® ØªÙ„Ù‚Ø§Ø¦ÙŠÙ‹Ø§. Ø­Ø¯Ù‘Ø¯ Ø§Ù„Ù…Ø³Ø§Ø± ÙˆØ§Ù†Ø³Ø®Ù‡ ÙŠØ¯ÙˆÙŠÙ‹Ø§.
                </p>
              )}
              {guide.command && (
                <div className="skill-install-command">
                  <span>
                    <Terminal size={15} /> Ø£Ù…Ø± Ø§Ù„ØªØ«Ø¨ÙŠØª
                  </span>
                  <code dir="ltr">{guide.command}</code>
                </div>
              )}
            </section>

            <section className="skill-install-steps" aria-labelledby="install-steps-title">
              <h2 id="install-steps-title">Ø§Ù„Ø®Ø·ÙˆØ§Øª</h2>
              {guide.steps.length ? (
                <ol>
                  {guide.steps.map((step, index) => (
                    <li key={`${index}-${step}`}>
                      <span>{index + 1}</span>
                      <p>{step}</p>
                    </li>
                  ))}
                </ol>
              ) : (
                <p>Ù„Ø§ ØªÙˆØ¬Ø¯ Ø®Ø·ÙˆØ§Øª Ø¥Ø¶Ø§ÙÙŠØ© Ù„Ù‡Ø°Ù‡ Ø§Ù„Ø­Ø²Ù…Ø©.</p>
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
                <ExternalLink size={16} /> Ù…Ø¹Ø§ÙŠÙ†Ø© Ø§Ù„Ù…Ù„ÙØ§Øª
              </Link>
              <button
                className="skill-install-primary-action"
                type="button"
                disabled={downloading}
                onClick={() => void downloadPackage()}
              >
                {downloading ? (
                  <LoaderCircle size={16} className="job-progress-spinner" />
                ) : (
                  <Download size={16} />
                )}
                ØªÙ†Ø²ÙŠÙ„ Ø§Ù„Ø­Ø²Ù…Ø©
              </button>
            </div>
          </>
        ) : null}
      </section>
    </main>
  );
}
