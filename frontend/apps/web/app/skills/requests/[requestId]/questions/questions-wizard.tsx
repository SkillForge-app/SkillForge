"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowLeft, ChevronRight, CircleHelp, LoaderCircle, Sparkles } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import LanguageToggle from "@/components/language-toggle";
import SafetyBlockPanel, { useFocusWhenShown } from "@/components/safety-block-panel";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi, type DesignRun } from "@/lib/api/design-runs";
import {
  classifyApiError,
  classifyThrown,
  describeApiError,
  errorLine,
  isBlock,
  type ApiErrorInfo,
  type ErrorContext,
} from "@/lib/api/errors";
import { useI18n } from "@/lib/i18n/client";

const api = designRunsApi(createApiClient());
type Question = DesignRun["questions"][number];
type AnswerValue = string | null;

const aboutKeys = new Set<string>([
  "audience",
  "outputs",
  "platforms",
  "scope",
  "tone",
  "constraints",
  "domain",
] satisfies Question["about"][]);

export default function QuestionsWizard({ requestId }: { requestId: string }) {
  const router = useRouter();
  const { locale, t, plural } = useI18n();
  const [questions, setQuestions] = useState<Question[]>([]);
  const [answers, setAnswers] = useState<Record<string, AnswerValue>>({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  // Failures are kept as what failed, not as text, so their message follows a language switch.
  const [failure, setFailure] = useState<{ info: ApiErrorInfo; context: ErrorContext } | null>(
    null,
  );
  const blocked =
    failure?.context === "answers" && isBlock(failure.info)
      ? describeApiError(failure.info, "answers", { locale })
      : null;
  const error = failure && !blocked ? errorLine(failure.info, failure.context, { locale }) : "";
  const [failureCount, setFailureCount] = useState(0);
  const failureRef = useFocusWhenShown<HTMLDivElement>(error || blocked ? failureCount : 0);

  useEffect(() => {
    const controller = new AbortController();
    async function loadQuestions() {
      try {
        const result = await api.get(requestId, { signal: controller.signal });
        if (!result.response.ok || result.error || !result.data) {
          if (result.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          setFailure({
            info: classifyApiError(result.response, result.error),
            context: "load_questions",
          });
          return;
        }

        if (result.data.status !== "needs_input" || result.data.questions.length === 0) {
          router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
          return;
        }
        setQuestions(result.data.questions);
      } catch (loadError) {
        if (loadError instanceof DOMException && loadError.name === "AbortError") return;
        setFailure({ info: classifyThrown(loadError), context: "load_questions" });
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void loadQuestions();
    return () => controller.abort();
  }, [requestId, router]);

  async function submitAnswers() {
    if (submitting || questions.length === 0) return;
    setSubmitting(true);
    setFailure(null);
    try {
      const result = await api.answer(requestId, {
        answers: questions.map((question) => ({
          question_id: question.id,
          text: answers[question.id]?.trim() || null,
        })),
      });
      if (!result.response.ok || result.error || !result.data) {
        if (result.response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return;
        }
        setFailure({
          info: classifyApiError(result.response, result.error, "answers"),
          context: "answers",
        });
        setFailureCount((count) => count + 1);
        return;
      }
      router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
    } catch (submitError) {
      setFailure({ info: classifyThrown(submitError, "answers"), context: "answers" });
      setFailureCount((count) => count + 1);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="questions-page">
      <header className="questions-topbar">
        <Link className="questions-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="questions-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="topbar-actions">
          <LanguageToggle />
          <Link className="questions-exit" href={`/skills/jobs/${encodeURIComponent(requestId)}`}>
            <ArrowLeft size={17} className="flip-rtl" />
            <span>{t("questions.back")}</span>
          </Link>
        </div>
      </header>

      <section className="questions-main" aria-labelledby="questions-title">
        <div className="questions-preview-label">
          <CircleHelp size={15} />
          {t("questions.label")}
        </div>
        {loading ? (
          <div className="questions-loading" role="status" aria-live="polite">
            <LoaderCircle size={18} className="job-progress-spinner" /> {t("questions.loading")}
          </div>
        ) : questions.length > 0 ? (
          <>
            <p className="questions-step-count">{plural("questions.count", questions.length)}</p>
            <div className="questions-heading">
              <h1 id="questions-title">{t("questions.title")}</h1>
              <p>{t("questions.intro")}</p>
            </div>
            <div className="questions-api-list">
              {questions.map((question, index) => (
                <article className="question-card" key={question.id}>
                  <span className="question-card-number">{index + 1}</span>
                  <div className="question-card-copy">
                    <AutoDir as="h2">{question.text}</AutoDir>
                    <AutoDir as="p">
                      {aboutKeys.has(question.about)
                        ? t(`questions.about.${question.about}`)
                        : question.about}
                    </AutoDir>
                  </div>
                  <label className="sr-only" htmlFor={`answer-${question.id}`}>
                    {t("questions.answerLabel")}
                  </label>
                  <textarea
                    id={`answer-${question.id}`}
                    className="question-textarea"
                    value={answers[question.id] ?? ""}
                    onChange={(event) =>
                      setAnswers((current) => ({
                        ...current,
                        [question.id]: event.target.value,
                      }))
                    }
                    placeholder={t("questions.answerPlaceholder")}
                    maxLength={500}
                    rows={3}
                  />
                </article>
              ))}
            </div>
            {blocked ? (
              <SafetyBlockPanel text={blocked} panelRef={failureRef} />
            ) : error ? (
              <div className="question-validation" role="alert" tabIndex={-1} ref={failureRef}>
                {error}
              </div>
            ) : null}
            <div className="questions-actions">
              <Link
                className="questions-back"
                href={`/skills/jobs/${encodeURIComponent(requestId)}`}
              >
                <ArrowLeft size={16} className="flip-rtl" /> {t("questions.backToStatus")}
              </Link>
              <button
                className="questions-continue"
                type="button"
                onClick={submitAnswers}
                disabled={submitting}
                aria-busy={submitting}
              >
                <span>{submitting ? t("questions.submitting") : t("questions.submit")}</span>
                {submitting ? (
                  <LoaderCircle size={17} className="job-progress-spinner" />
                ) : (
                  <ChevronRight size={17} className="flip-rtl" />
                )}
              </button>
            </div>
          </>
        ) : (
          <div className="questions-heading">
            <h1 id="questions-title">{t("questions.emptyTitle")}</h1>
            <p role={error ? "alert" : undefined}>{error || t("questions.emptyIntro")}</p>
            <Link
              className="questions-continue"
              href={`/skills/jobs/${encodeURIComponent(requestId)}`}
            >
              {t("questions.backToProgress")}
            </Link>
          </div>
        )}
        <p className="questions-request-id">
          {t("questions.requestId")} <span dir="ltr">{requestId}</span>
        </p>
      </section>
    </main>
  );
}
