"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowRight, ChevronLeft, CircleHelp, LoaderCircle, Sparkles } from "lucide-react";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi, type DesignRun } from "@/lib/api/design-runs";

const api = designRunsApi(createApiClient());
type Question = DesignRun["questions"][number];
type AnswerValue = string | null;

const aboutLabels: Record<Question["about"], string> = {
  audience: "Ø§Ù„Ø¬Ù…Ù‡ÙˆØ±",
  outputs: "Ø§Ù„Ù…Ø®Ø±Ø¬Ø§Øª",
  platforms: "Ø§Ù„Ù…Ù†ØµØ§Øª",
  scope: "Ø§Ù„Ù†Ø·Ø§Ù‚",
  tone: "Ø§Ù„Ù†Ø¨Ø±Ø©",
  constraints: "Ø§Ù„Ù‚ÙŠÙˆØ¯",
  domain: "Ø§Ù„Ù…Ø¬Ø§Ù„",
};

export default function QuestionsWizard({ requestId }: { requestId: string }) {
  const router = useRouter();
  const [questions, setQuestions] = useState<Question[]>([]);
  const [answers, setAnswers] = useState<Record<string, AnswerValue>>({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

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
          throw new Error("Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø­Ù…Ù‘Ù„ Ø£Ø³Ø¦Ù„Ø© Ø§Ù„Ø·Ù„Ø¨.");
        }

        if (result.data.status !== "needs_input" || result.data.questions.length === 0) {
          router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
          return;
        }
        setQuestions(result.data.questions);
      } catch (loadError) {
        if (loadError instanceof DOMException && loadError.name === "AbortError") return;
        setError(loadError instanceof Error ? loadError.message : "Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø­Ù…Ù‘Ù„ Ø£Ø³Ø¦Ù„Ø© Ø§Ù„Ø·Ù„Ø¨.");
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
    setError("");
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
        throw new Error("Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø¨Ø¹Øª Ø§Ù„Ø¥Ø¬Ø§Ø¨Ø§Øª. Ø±Ø§Ø¬Ø¹Ù‡Ø§ ÙˆØ­Ø§ÙˆÙ„ ØªØ§Ù†ÙŠ.");
      }
      router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø¨Ø¹Øª Ø§Ù„Ø¥Ø¬Ø§Ø¨Ø§Øª.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="questions-page" dir="rtl">
      <header className="questions-topbar">
        <Link className="questions-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="questions-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="questions-exit" href={`/skills/jobs/${encodeURIComponent(requestId)}`}>
          <ArrowRight size={17} />
          <span>Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ø­Ø§Ù„Ø© Ø§Ù„Ø·Ù„Ø¨</span>
        </Link>
      </header>

      <section className="questions-main" aria-labelledby="questions-title">
        <div className="questions-preview-label">
          <CircleHelp size={15} />
          Ø£Ø³Ø¦Ù„Ø© ØªÙˆØ¶ÙŠØ­ Ø§Ù„Ø·Ù„Ø¨
        </div>
        {loading ? (
          <div className="questions-loading" role="status" aria-live="polite">
            <LoaderCircle size={18} className="job-progress-spinner" /> Ø¨Ù†Ø­Ù…Ù‘Ù„ Ø§Ù„Ø£Ø³Ø¦Ù„Ø© Ù…Ù† Ø§Ù„Ø·Ù„Ø¨â€¦
          </div>
        ) : questions.length > 0 ? (
          <>
            <p className="questions-step-count">Ø¹Ø¯Ø¯ Ø§Ù„Ø£Ø³Ø¦Ù„Ø©: {questions.length}</p>
            <div className="questions-heading">
              <h1 id="questions-title">Ø®Ù„Ù‘ÙŠÙ†Ø§ Ù†ÙˆØ¶Ø­ Ø´ÙˆÙŠØ© ØªÙØ§ØµÙŠÙ„</h1>
              <p>Ø§Ù„Ø£Ø³Ø¦Ù„Ø© Ø¯ÙŠ Ø¬Ø§ÙŠØ© Ù…Ù† Ø·Ù„Ø¨Ùƒ. Ø¬Ø§ÙˆØ¨ Ø§Ù„Ù„ÙŠ ØªÙ‚Ø¯Ø± Ø¹Ù„ÙŠÙ‡ØŒ ÙˆØ³ÙŠØ¨ Ø§Ù„Ø³Ø¤Ø§Ù„ ÙØ§Ø¶ÙŠ Ù„Ùˆ Ø¹Ø§ÙŠØ² ØªØªØ®Ø·Ø§Ù‡.</p>
            </div>
            <div className="questions-api-list">
              {questions.map((question, index) => (
                <article className="question-card" key={question.id}>
                  <span className="question-card-number">{index + 1}</span>
                  <div className="question-card-copy">
                    <h2>{question.text}</h2>
                    <p>{aboutLabels[question.about]}</p>
                  </div>
                  <label className="sr-only" htmlFor={`answer-${question.id}`}>
                    Ø¥Ø¬Ø§Ø¨ØªÙƒ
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
                    placeholder="Ø§ÙƒØªØ¨ Ø¥Ø¬Ø§Ø¨ØªÙƒ Ø£Ùˆ Ø§ØªØ±ÙƒÙ‡ ÙØ§Ø±ØºÙ‹Ø§ Ù„Ù„ØªØ®Ø·ÙŠ"
                    maxLength={500}
                    rows={3}
                  />
                </article>
              ))}
            </div>
            {error && (
              <p className="question-validation" role="alert">
                {error}
              </p>
            )}
            <div className="questions-actions">
              <Link
                className="questions-back"
                href={`/skills/jobs/${encodeURIComponent(requestId)}`}
              >
                <ArrowRight size={16} /> Ø­Ø§Ù„Ø© Ø§Ù„Ø·Ù„Ø¨
              </Link>
              <button
                className="questions-continue"
                type="button"
                onClick={submitAnswers}
                disabled={submitting}
              >
                <span>{submitting ? "Ø¨Ù†Ø¨Ø¹Øª Ø§Ù„Ø¥Ø¬Ø§Ø¨Ø§Øªâ€¦" : "Ø¥Ø±Ø³Ø§Ù„ Ø§Ù„Ø¥Ø¬Ø§Ø¨Ø§Øª"}</span>
                {submitting ? (
                  <LoaderCircle size={17} className="job-progress-spinner" />
                ) : (
                  <ChevronLeft size={17} />
                )}
              </button>
            </div>
          </>
        ) : (
          <div className="questions-heading">
            <h1 id="questions-title">Ù…Ø´ Ù‚Ø§Ø¯Ø±ÙŠÙ† Ù†Ø¹Ø±Ø¶ Ø§Ù„Ø£Ø³Ø¦Ù„Ø©</h1>
            <p role={error ? "alert" : undefined}>
              {error || "Ø§Ù„Ø·Ù„Ø¨ Ù…ÙÙŠÙ‡ÙˆØ´ Ø£Ø³Ø¦Ù„Ø© Ù…Ø­ØªØ§Ø¬Ø© Ø¥Ø¬Ø§Ø¨Ø© Ø¯Ù„ÙˆÙ‚ØªÙŠ."}
            </p>
            <Link
              className="questions-continue"
              href={`/skills/jobs/${encodeURIComponent(requestId)}`}
            >
              Ø§Ù„Ø±Ø¬ÙˆØ¹ Ù„Ù„ØªÙ‚Ø¯Ù…
            </Link>
          </div>
        )}
        <p className="questions-request-id">
          Ù…Ø¹Ø±Ù‘Ù Ø§Ù„Ø·Ù„Ø¨: <span dir="ltr">{requestId}</span>
        </p>
      </section>
    </main>
  );
}

