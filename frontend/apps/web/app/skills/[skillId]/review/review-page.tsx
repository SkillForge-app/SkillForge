"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, BookOpenCheck, CircleHelp, LoaderCircle, Sparkles } from "lucide-react";
import {
  SchemaDrivenForm,
  createInitialValue,
  type JsonSchema,
  type SchemaValidationIssue,
} from "@/components/schema-driven-form";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi } from "@/lib/api/design-runs";
import { specsApi, type SpecValidation } from "@/lib/api/specs";
import skillSpecSchemaFile from "@/lib/skillspec/schema.json";

const skillSpecSchema = skillSpecSchemaFile as JsonSchema;
const client = createApiClient();
const designRuns = designRunsApi(client);
const specs = specsApi(client);

function validationIssues(result: SpecValidation): SchemaValidationIssue[] {
  return [...result.errors, ...result.warnings].map((issue) => ({
    ...issue,
    severity: issue.severity.toLowerCase() === "warning" ? "warning" : "error",
  }));
}

export default function SkillReviewPage({ skillId }: { skillId: string }) {
  const router = useRouter();
  const [projectId, setProjectId] = useState<string | null>(null);
  const [spec, setSpec] = useState<Record<string, unknown>>(() =>
    createInitialValue(skillSpecSchema),
  );
  const [hasUnsavedEdits, setHasUnsavedEdits] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<"validate" | "save" | null>(null);
  const [issues, setIssues] = useState<SchemaValidationIssue[]>([]);
  const [validation, setValidation] = useState<SpecValidation | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const latestValidation = useMemo(() => JSON.stringify(spec), [spec]);
  const [validatedSpec, setValidatedSpec] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    async function loadSpec() {
      try {
        const runResult = await designRuns.get(skillId, { signal: controller.signal });
        if (!runResult.response.ok || runResult.error || !runResult.data) {
          if (runResult.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new Error("ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ø·Ù„Ø¨ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©.");
        }

        const run = runResult.data;
        if (!run.spec_version_id) throw new Error("Ù„Ø§ ØªÙˆØ¬Ø¯ Ù†Ø³Ø®Ø© Ù…ÙˆØ§ØµÙØ§Øª Ù…Ø±ØªØ¨Ø·Ø© Ø¨Ø§Ù„Ø·Ù„Ø¨ Ø¨Ø¹Ø¯.");
        const versionsResult = await specs.listVersions(run.project_id);
        if (!versionsResult.response.ok || versionsResult.error || !versionsResult.data) {
          if (versionsResult.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new Error("ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ù†Ø³Ø® Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª.");
        }

        const version = versionsResult.data.find((item) => item.id === run.spec_version_id);
        if (!version) throw new Error("Ù†Ø³Ø®Ø© Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª Ø§Ù„Ù…Ø±ØªØ¨Ø·Ø© Ø¨Ø§Ù„Ø·Ù„Ø¨ ØºÙŠØ± Ù…ÙˆØ¬ÙˆØ¯Ø©.");
        if (active) {
          setProjectId(run.project_id);
          setSpec(version.spec_data);
        }
      } catch (loadError) {
        if (!active || (loadError instanceof DOMException && loadError.name === "AbortError"))
          return;
        setError(loadError instanceof Error ? loadError.message : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª.");
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadSpec();
    return () => {
      active = false;
      controller.abort();
    };
  }, [router, skillId]);

  function updateSpec(next: Record<string, unknown>) {
    setSpec(next);
    setHasUnsavedEdits(true);
    setValidation(null);
    setValidatedSpec(null);
    setIssues([]);
    setMessage("");
    setError("");
  }

  async function validateSpec() {
    setBusy("validate");
    setError("");
    setMessage("");
    try {
      const result = await specs.validate(spec);
      if (!result.response.ok || result.error || !result.data) {
        if (result.response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return;
        }
        throw new Error("ØªØ¹Ø°Ø± Ø§Ù„ØªØ­Ù‚Ù‚ Ù…Ù† Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª. Ø­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰.");
      }
      setValidation(result.data);
      setValidatedSpec(JSON.stringify(spec));
      setIssues(validationIssues(result.data));
      setMessage(
        result.data.errors.length
          ? "Ø±Ø§Ø¬Ø¹ Ø§Ù„Ø£Ø®Ø·Ø§Ø¡ Ø¨Ø¬Ø§Ù†Ø¨ Ø§Ù„Ø­Ù‚ÙˆÙ„ Ù‚Ø¨Ù„ Ø§Ù„Ø­ÙØ¸."
          : result.data.warnings.length
            ? "Ø§Ù„ØªØ­Ù‚Ù‚ Ø§ÙƒØªÙ…Ù„. ØªÙ‚Ø¯Ø± ØªØ­ÙØ¸ Ø§Ù„Ù†Ø³Ø®Ø© Ù…Ø¹ Ù…Ø±Ø§Ø¬Ø¹Ø© Ø§Ù„ØªØ­Ø°ÙŠØ±Ø§Øª."
            : "Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª Ø³Ù„ÙŠÙ…Ø© ÙˆØ¬Ø§Ù‡Ø²Ø© Ù„Ù„Ø­ÙØ¸.",
      );
    } catch (validationError) {
      setError(validationError instanceof Error ? validationError.message : "ÙØ´Ù„ Ø§Ù„ØªØ­Ù‚Ù‚.");
    } finally {
      setBusy(null);
    }
  }

  async function saveVersion() {
    if (!projectId || !validation?.valid || validatedSpec !== latestValidation) return;
    setBusy("save");
    setError("");
    try {
      const result = await specs.createVersion(projectId, spec);
      if (!result.response.ok || result.error || !result.data) {
        if (result.response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return;
        }
        throw new Error("ØªØ¹Ø°Ø± Ø­ÙØ¸ Ù†Ø³Ø®Ø© Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª. Ø­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰.");
      }
      window.sessionStorage.setItem(`skillforge_reviewed_spec_version:${skillId}`, result.data.id);
      setHasUnsavedEdits(false);
      setMessage(`ØªÙ… Ø­ÙØ¸ Ø§Ù„Ù†Ø³Ø®Ø© Ø±Ù‚Ù… ${result.data.version_number}.`);
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "ØªØ¹Ø°Ø± Ø­ÙØ¸ Ø§Ù„Ù†Ø³Ø®Ø©.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="skill-review-page" dir="rtl">
      <header className="skill-review-topbar">
        <Link className="skill-review-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="skill-review-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link
          className="skill-review-back"
          href={`/skills/jobs/${encodeURIComponent(skillId)}/result`}
        >
          <ArrowRight size={17} /> Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ù†ØªÙŠØ¬Ø©
        </Link>
      </header>

      <section className="skill-review-main" aria-labelledby="review-title" aria-busy={loading}>
        <div className="skill-review-eyebrow">
          <BookOpenCheck size={15} /> Ù…Ø±Ø§Ø¬Ø¹Ø© Ø§Ù„Ù…Ù‡Ø§Ø±Ø©
        </div>
        <div className="skill-review-title-row">
          <div>
            <h1 id="review-title">Ø±Ø§Ø¬Ø¹ Ù…ÙˆØ§ØµÙØ§Øª Ø§Ù„Ù…Ù‡Ø§Ø±Ø©</h1>
            <p>Ø¹Ø¯Ù‘Ù„ Ø§Ù„Ø­Ù‚ÙˆÙ„ØŒ ØªØ­Ù‚Ù‘Ù‚ Ù…Ù†Ù‡Ø§ØŒ Ø«Ù… Ø§Ø­ÙØ¸Ù‡Ø§ ÙƒÙ†Ø³Ø®Ø© Ø¬Ø¯ÙŠØ¯Ø©.</p>
          </div>
          <span className="skill-review-schema-version">SkillSpec v0.2</span>
        </div>

        <div className="skill-review-contract-note" role="note">
          <CircleHelp size={17} />
          <p>Ø§Ù„Ø­ÙØ¸ ÙŠÙ†Ø´Ø¦ Ù†Ø³Ø®Ø© Ø¬Ø¯ÙŠØ¯Ø©. Ø£Ø®Ø·Ø§Ø¡ Ø§Ù„ØªØ­Ù‚Ù‚ ØªÙ…Ù†Ø¹ Ø§Ù„Ø­ÙØ¸ØŒ ÙˆØ§Ù„ØªØ­Ø°ÙŠØ±Ø§Øª Ù„Ø§ ØªÙ…Ù†Ø¹Ù‡.</p>
        </div>

        {loading ? (
          <p className="skill-review-dirty" role="status">
            Ø¬Ø§Ø±Ù ØªØ­Ù…ÙŠÙ„ Ù…ÙˆØ§ØµÙØ§Øª Ø§Ù„Ù…Ù‡Ø§Ø±Ø©â€¦
          </p>
        ) : error && !projectId ? (
          <p className="skill-review-dirty" role="alert">
            {error}
          </p>
        ) : (
          <>
            {hasUnsavedEdits && (
              <p className="skill-review-dirty" role="status">
                ØªÙˆØ¬Ø¯ ØªØºÙŠÙŠØ±Ø§Øª ØºÙŠØ± Ù…Ø­ÙÙˆØ¸Ø©.
              </p>
            )}
            <SchemaDrivenForm
              schema={skillSpecSchema}
              value={spec}
              issues={issues}
              onChange={updateSpec}
            />
            {message && (
              <p className="skill-review-dirty" role="status">
                {message}
              </p>
            )}
            {error && (
              <p className="skill-review-dirty" role="alert">
                {error}
              </p>
            )}
            <div className="skill-review-actions">
              <button
                type="button"
                className="skill-review-button"
                disabled={busy !== null || !hasUnsavedEdits}
                onClick={() => void validateSpec()}
              >
                {busy === "validate" && <LoaderCircle size={15} className="job-progress-spinner" />}
                ØªØ­Ù‚Ù‘Ù‚ Ù…Ù† Ø§Ù„Ù…ÙˆØ§ØµÙØ§Øª
              </button>
              <button
                type="button"
                className="skill-review-button skill-review-button-primary"
                disabled={
                  busy !== null ||
                  !hasUnsavedEdits ||
                  !validation?.valid ||
                  validatedSpec !== latestValidation
                }
                onClick={() => void saveVersion()}
              >
                {busy === "save" && <LoaderCircle size={15} className="job-progress-spinner" />}
                Ø§Ø­ÙØ¸ Ù†Ø³Ø®Ø© Ø¬Ø¯ÙŠØ¯Ø©
              </button>
            </div>
          </>
        )}
        <p className="skill-review-id">
          Ù…Ø¹Ø±Ù‘Ù Ø§Ù„Ø·Ù„Ø¨: <span dir="ltr">{skillId}</span>
        </p>
      </section>
    </main>
  );
}
