"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, BookOpenCheck, CircleHelp, LoaderCircle, Sparkles } from "lucide-react";
import {
  SchemaDrivenForm,
  createInitialValue,
  type JsonSchema,
  type SchemaValidationIssue,
} from "@/components/schema-driven-form";
import LanguageToggle from "@/components/language-toggle";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi } from "@/lib/api/design-runs";
import {
  classifyApiError,
  classifyThrown,
  errorLine,
  type ApiErrorInfo,
  type ErrorContext,
} from "@/lib/api/errors";
import { useI18n } from "@/lib/i18n/client";
import { specsApi, type SpecValidation } from "@/lib/api/specs";
import { readReviewedSpecVersion, saveReviewedSpecVersion } from "@/lib/skill-session";
import skillSpecSchemaFile from "@/lib/skillspec/schema.json";

const skillSpecSchema = skillSpecSchemaFile as JsonSchema;
const client = createApiClient();
const designRuns = designRunsApi(client);
const specs = specsApi(client);

type LoadFailure = { kind: "api"; info: ApiErrorInfo } | { kind: "notReady" | "versionMissing" };
type Message =
  { kind: "hasErrors" | "validWithWarnings" | "valid" } | { kind: "saved"; number: number };

/** Stops loading with what went wrong. */
class FailedLoad extends Error {
  constructor(readonly failure: LoadFailure) {
    super("spec load failed");
  }
}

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
  const { locale, t } = useI18n();
  const [projectId, setProjectId] = useState<string | null>(null);
  const [spec, setSpec] = useState<Record<string, unknown>>(() =>
    createInitialValue(skillSpecSchema),
  );
  const [hasUnsavedEdits, setHasUnsavedEdits] = useState(false);
  const [loading, setLoading] = useState(true);
  // Failures and messages are kept as what happened, not as text, so they follow a language switch.
  const [loadFailure, setLoadFailure] = useState<LoadFailure | null>(null);
  const [busy, setBusy] = useState<"validate" | "save" | null>(null);
  const [issues, setIssues] = useState<SchemaValidationIssue[]>([]);
  const [validation, setValidation] = useState<SpecValidation | null>(null);
  const [messageState, setMessage] = useState<Message | null>(null);
  const [failure, setError] = useState<{ info: ApiErrorInfo; context: ErrorContext } | null>(null);
  const loadError = !loadFailure
    ? ""
    : loadFailure.kind === "api"
      ? errorLine(loadFailure.info, "load_spec", { locale })
      : t(`review.${loadFailure.kind}`);
  const message = !messageState
    ? ""
    : messageState.kind === "saved"
      ? t("review.saved", { number: messageState.number })
      : t(`review.${messageState.kind}`);
  const error = failure ? errorLine(failure.info, failure.context, { locale }) : "";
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
          throw new FailedLoad({
            kind: "api",
            info: classifyApiError(runResult.response, runResult.error),
          });
        }

        const run = runResult.data;
        if (!run.spec_version_id) throw new FailedLoad({ kind: "notReady" });
        const versionsResult = await specs.listVersions(run.project_id, controller.signal);
        if (!versionsResult.response.ok || versionsResult.error || !versionsResult.data) {
          if (versionsResult.response.status === 401) return signOut();
          throw new FailedLoad({
            kind: "api",
            info: classifyApiError(versionsResult.response, versionsResult.error),
          });
        }

        // Show the version saved here last, so a reload does not bring back the older one.
        const wanted = readReviewedSpecVersion(skillId) ?? run.spec_version_id;
        const version =
          versionsResult.data.find((item) => item.id === wanted) ??
          versionsResult.data.find((item) => item.id === run.spec_version_id);
        if (!version) throw new FailedLoad({ kind: "versionMissing" });
        if (active) {
          setProjectId(run.project_id);
          setSpec(version.spec_data);
        }
      } catch (caught) {
        if (!active || isAbort(caught)) return;
        setLoadFailure(
          caught instanceof FailedLoad
            ? caught.failure
            : { kind: "api", info: classifyThrown(caught) },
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
    setMessage(null);
    setError(null);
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
        setError({ info: classifyApiError(result.response, result.error), context });
        return null;
      }
      return result.data;
    } catch (caught) {
      if (!isAbort(caught)) setError({ info: classifyThrown(caught), context });
      return null;
    }
  }

  async function validateSpec() {
    setBusy("validate");
    setError(null);
    setMessage(null);
    const checked = JSON.stringify(spec);
    const result = await runAction("validate_spec", (signal) => specs.validate(spec, signal));
    if (result) {
      setValidation(result);
      setValidatedSpec(checked);
      setIssues(validationIssues(result));
      setMessage({
        kind: result.errors.length
          ? "hasErrors"
          : result.warnings.length
            ? "validWithWarnings"
            : "valid",
      });
    }
    setBusy(null);
  }

  async function saveVersion() {
    if (!projectId || !validation?.valid || validatedSpec !== latestValidation) return;
    setBusy("save");
    setError(null);
    const result = await runAction("save_spec", (signal) =>
      specs.createVersion(projectId, spec, signal),
    );
    if (result) {
      saveReviewedSpecVersion(skillId, result.id);
      setHasUnsavedEdits(false);
      setMessage({ kind: "saved", number: result.version_number });
    }
    setBusy(null);
  }

  return (
    <main className="skill-review-page">
      <header className="skill-review-topbar">
        <Link className="skill-review-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="skill-review-brand-mark">
            <Sparkles size={18} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="topbar-actions">
          <LanguageToggle />
          <Link
            className="skill-review-back"
            href={`/skills/jobs/${encodeURIComponent(skillId)}/result`}
          >
            <ArrowLeft size={17} className="flip-rtl" /> {t("review.back")}
          </Link>
        </div>
      </header>

      <section className="skill-review-main" aria-labelledby="review-title" aria-busy={loading}>
        <div className="skill-review-eyebrow">
          <BookOpenCheck size={15} /> {t("review.eyebrow")}
        </div>
        <div className="skill-review-title-row">
          <div>
            <h1 id="review-title">{t("review.title")}</h1>
            <p>{t("review.lead")}</p>
          </div>
          <span className="skill-review-schema-version">SkillSpec v0.2</span>
        </div>

        <div className="skill-review-contract-note" role="note">
          <CircleHelp size={17} />
          <p>{t("review.note")}</p>
        </div>

        {loading ? (
          <p className="skill-review-dirty" role="status">
            {t("review.loading")}
          </p>
        ) : loadError ? (
          <p className="skill-review-dirty" role="alert">
            {loadError}
          </p>
        ) : (
          <>
            {hasUnsavedEdits && (
              <p className="skill-review-dirty" role="status">
                {t("review.unsaved")}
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
                {t("review.validate")}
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
                {t("review.save")}
              </button>
            </div>
          </>
        )}
        <p className="skill-review-id">
          {t("review.requestId")} <span dir="ltr">{skillId}</span>
        </p>
      </section>
    </main>
  );
}
