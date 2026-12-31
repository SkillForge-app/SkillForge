"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, BookOpenCheck, CircleHelp, LoaderCircle, Sparkles } from "lucide-react";
import {
  SchemaDrivenForm,
  createInitialValue,
  type JsonSchema,
  type SchemaValidationIssue,
} from "@/components/schema-driven-form";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi } from "@/lib/api/design-runs";
import { classifyApiError, classifyThrown, errorLine, type ErrorContext } from "@/lib/api/errors";
import { specsApi, type SpecValidation } from "@/lib/api/specs";
import { readReviewedSpecVersion, saveReviewedSpecVersion } from "@/lib/skill-session";
import skillSpecSchemaFile from "@/lib/skillspec/schema.json";

const skillSpecSchema = skillSpecSchemaFile as JsonSchema;
const client = createApiClient();
const designRuns = designRunsApi(client);
const specs = specsApi(client);

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  back: "العودة للنتيجة",
  eyebrow: "مراجعة المهارة",
  title: "راجع مواصفات المهارة",
  lead: "عدّل الحقول، تحقّق منها، ثم احفظها كنسخة جديدة.",
  note: "الحفظ ينشئ نسخة جديدة. أخطاء التحقق تمنع الحفظ، والتحذيرات لا تمنعه.",
  loading: "جارٍ تحميل مواصفات المهارة…",
  notReady: "الطلب لسه ما طلّعش مواصفات. استنى لما يكتمل وارجع هنا.",
  versionMissing: "نسخة المواصفات المرتبطة بالطلب مش موجودة.",
  unsaved: "توجد تغييرات غير محفوظة.",
  hasErrors: "راجع الأخطاء بجانب الحقول قبل الحفظ.",
  validWithWarnings: "التحقق اكتمل. تقدر تحفظ النسخة مع مراجعة التحذيرات.",
  valid: "المواصفات سليمة وجاهزة للحفظ.",
  saved: (versionNumber: number) => `تم حفظ النسخة رقم ${versionNumber}.`,
  validate: "تحقّق من المواصفات",
  save: "احفظ نسخة جديدة",
  requestId: "معرّف الطلب:",
};

/** An error whose message is already the text to show. */
class ShownError extends Error {}

function validationIssues(result: SpecValidation): SchemaValidationIssue[] {
  return [...result.errors, ...result.warnings].map((issue) => ({
    ...issue,
    severity: issue.severity.toLowerCase() === "warning" ? "warning" : "error",
  }));
}

function isAbort(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError";
}

export default function SkillReviewPage({ skillId }: { skillId: string }) {
  const router = useRouter();
  const [projectId, setProjectId] = useState<string | null>(null);
  const [spec, setSpec] = useState<Record<string, unknown>>(() =>
    createInitialValue(skillSpecSchema),
  );
  const [hasUnsavedEdits, setHasUnsavedEdits] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState<"validate" | "save" | null>(null);
  const [issues, setIssues] = useState<SchemaValidationIssue[]>([]);
  const [validation, setValidation] = useState<SpecValidation | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const latestValidation = useMemo(() => JSON.stringify(spec), [spec]);
  const [validatedSpec, setValidatedSpec] = useState<string | null>(null);
  // Validate and save run outside the effect; this aborts them when the page unmounts.
  const actions = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    actions.current = controller;
    let active = true;

    function signOut() {
      clearAccessToken();
      router.replace("/auth/sign-in");
    }

    async function loadSpec() {
      try {
        const runResult = await designRuns.get(skillId, { signal: controller.signal });
        if (!runResult.response.ok || runResult.error || !runResult.data) {
          if (runResult.response.status === 401) return signOut();
          throw new ShownError(
            errorLine(classifyApiError(runResult.response, runResult.error), "load_spec"),
          );
        }

        const run = runResult.data;
        if (!run.spec_version_id) throw new ShownError(text.notReady);
        const versionsResult = await specs.listVersions(run.project_id, controller.signal);
        if (!versionsResult.response.ok || versionsResult.error || !versionsResult.data) {
          if (versionsResult.response.status === 401) return signOut();
          throw new ShownError(
            errorLine(classifyApiError(versionsResult.response, versionsResult.error), "load_spec"),
          );
        }

        // Show the version saved here last, so a reload does not bring back the older one.
        const wanted = readReviewedSpecVersion(skillId) ?? run.spec_version_id;
        const version =
          versionsResult.data.find((item) => item.id === wanted) ??
          versionsResult.data.find((item) => item.id === run.spec_version_id);
        if (!version) throw new ShownError(text.versionMissing);
        if (active) {
          setProjectId(run.project_id);
          setSpec(version.spec_data);
        }
      } catch (caught) {
        if (!active || isAbort(caught)) return;
        setLoadError(
          caught instanceof ShownError
            ? caught.message
            : errorLine(classifyThrown(caught), "load_spec"),
        );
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

  /** Runs one action; returns null when it failed (the error is shown) or signed the user out. */
  async function runAction<T>(
    context: ErrorContext,
    call: (signal: AbortSignal | undefined) => Promise<{
      data?: T;
      error?: unknown;
      response: Response;
    }>,
  ): Promise<T | null> {
    const signal = actions.current?.signal;
    try {
      const result = await call(signal);
      if (!result.response.ok || result.error || !result.data) {
        if (result.response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return null;
        }
        setError(errorLine(classifyApiError(result.response, result.error), context));
        return null;
      }
      return result.data;
    } catch (caught) {
      if (!isAbort(caught)) setError(errorLine(classifyThrown(caught), context));
      return null;
    }
  }

  async function validateSpec() {
    setBusy("validate");
    setError("");
    setMessage("");
    const checked = JSON.stringify(spec);
    const result = await runAction("validate_spec", (signal) => specs.validate(spec, signal));
    if (result) {
      setValidation(result);
      setValidatedSpec(checked);
      setIssues(validationIssues(result));
      setMessage(
        result.errors.length
          ? text.hasErrors
          : result.warnings.length
            ? text.validWithWarnings
            : text.valid,
      );
    }
    setBusy(null);
  }

  async function saveVersion() {
    if (!projectId || !validation?.valid || validatedSpec !== latestValidation) return;
    setBusy("save");
    setError("");
    const result = await runAction("save_spec", (signal) =>
      specs.createVersion(projectId, spec, signal),
    );
    if (result) {
      saveReviewedSpecVersion(skillId, result.id);
      setHasUnsavedEdits(false);
      setMessage(text.saved(result.version_number));
    }
    setBusy(null);
  }

  return (
    <main className="skill-review-page" dir="rtl">
      <header className="skill-review-topbar">
        <Link className="skill-review-brand" href="/" aria-label={text.home}>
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
          <ArrowRight size={17} /> {text.back}
        </Link>
      </header>

      <section className="skill-review-main" aria-labelledby="review-title" aria-busy={loading}>
        <div className="skill-review-eyebrow">
          <BookOpenCheck size={15} /> {text.eyebrow}
        </div>
        <div className="skill-review-title-row">
          <div>
            <h1 id="review-title">{text.title}</h1>
            <p>{text.lead}</p>
          </div>
          <span className="skill-review-schema-version">SkillSpec v0.2</span>
        </div>

        <div className="skill-review-contract-note" role="note">
          <CircleHelp size={17} />
          <p>{text.note}</p>
        </div>

        {loading ? (
          <p className="skill-review-dirty" role="status">
            {text.loading}
          </p>
        ) : loadError ? (
          <p className="skill-review-dirty" role="alert">
            {loadError}
          </p>
        ) : (
          <>
            {hasUnsavedEdits && (
              <p className="skill-review-dirty" role="status">
                {text.unsaved}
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
                aria-busy={busy === "validate"}
                onClick={() => void validateSpec()}
              >
                {busy === "validate" && <LoaderCircle size={15} className="job-progress-spinner" />}
                {text.validate}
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
                aria-busy={busy === "save"}
                onClick={() => void saveVersion()}
              >
                {busy === "save" && <LoaderCircle size={15} className="job-progress-spinner" />}
                {text.save}
              </button>
            </div>
          </>
        )}
        <p className="skill-review-id">
          {text.requestId} <span dir="ltr">{skillId}</span>
        </p>
      </section>
    </main>
  );
}
