"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowRight, ChevronLeft, CircleHelp, LoaderCircle, Sparkles } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import SafetyBlockPanel, { useFocusWhenShown } from "@/components/safety-block-panel";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { designRunsApi, type DesignRun } from "@/lib/api/design-runs";
import {
  classifyApiError,
  classifyThrown,
  describeApiError,
  errorLine,
  isBlock,
  type ErrorText,
} from "@/lib/api/errors";

const api = designRunsApi(createApiClient());
type Question = DesignRun["questions"][number];
type AnswerValue = string | null;

const aboutLabels: Record<Question["about"], string> = {
  audience: "الجمهور",
  outputs: "المخرجات",
  platforms: "المنصات",
  scope: "النطاق",
  tone: "النبرة",
  constraints: "القيود",
  domain: "المجال",
};

export default function QuestionsWizard({ requestId }: { requestId: string }) {
  const router = useRouter();
  const [questions, setQuestions] = useState<Question[]>([]);
  const [answers, setAnswers] = useState<Record<string, AnswerValue>>({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState<ErrorText | null>(null);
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
          setError(errorLine(classifyApiError(result.response, result.error), "load_questions"));
          return;
        }

        if (result.data.status !== "needs_input" || result.data.questions.length === 0) {
          router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
          return;
        }
        setQuestions(result.data.questions);
      } catch (loadError) {
        if (loadError instanceof DOMException && loadError.name === "AbortError") return;
        setError(errorLine(classifyThrown(loadError), "load_questions"));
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
    setBlocked(null);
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
        const info = classifyApiError(result.response, result.error, "answers");
        if (isBlock(info)) setBlocked(describeApiError(info, "answers"));
        else setError(errorLine(info, "answers"));
        setFailureCount((count) => count + 1);
        return;
      }
      router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
    } catch (submitError) {
      setError(errorLine(classifyThrown(submitError, "answers"), "answers"));
      setFailureCount((count) => count + 1);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="questions-page" dir="rtl">
      <header className="questions-topbar">
        <Link className="questions-brand" href="/" aria-label="SkillForge — الرئيسية">
          <span className="questions-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="questions-exit" href={`/skills/jobs/${encodeURIComponent(requestId)}`}>
          <ArrowRight size={17} />
          <span>العودة لحالة الطلب</span>
        </Link>
      </header>

      <section className="questions-main" aria-labelledby="questions-title">
        <div className="questions-preview-label">
          <CircleHelp size={15} />
          أسئلة توضيح الطلب
        </div>
        {loading ? (
          <div className="questions-loading" role="status" aria-live="polite">
            <LoaderCircle size={18} className="job-progress-spinner" /> بنحمّل الأسئلة من الطلب…
          </div>
        ) : questions.length > 0 ? (
          <>
            <p className="questions-step-count">عدد الأسئلة: {questions.length}</p>
            <div className="questions-heading">
              <h1 id="questions-title">خلّينا نوضح شوية تفاصيل</h1>
              <p>الأسئلة دي جاية من طلبك. جاوب اللي تقدر عليه، وسيب السؤال فاضي لو عايز تتخطاه.</p>
            </div>
            <div className="questions-api-list">
              {questions.map((question, index) => (
                <article className="question-card" key={question.id}>
                  <span className="question-card-number">{index + 1}</span>
                  <div className="question-card-copy">
                    <AutoDir as="h2">{question.text}</AutoDir>
                    <AutoDir as="p">{aboutLabels[question.about] ?? question.about}</AutoDir>
                  </div>
                  <label className="sr-only" htmlFor={`answer-${question.id}`}>
                    إجابتك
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
                    placeholder="اكتب إجابتك أو اتركه فارغًا للتخطي"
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
                <ArrowRight size={16} /> حالة الطلب
              </Link>
              <button
                className="questions-continue"
                type="button"
                onClick={submitAnswers}
                disabled={submitting}
                aria-busy={submitting}
              >
                <span>{submitting ? "بنبعت الإجابات…" : "إرسال الإجابات"}</span>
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
            <h1 id="questions-title">مش قادرين نعرض الأسئلة</h1>
            <p role={error ? "alert" : undefined}>
              {error || "الطلب مفيهوش أسئلة محتاجة إجابة دلوقتي."}
            </p>
            <Link
              className="questions-continue"
              href={`/skills/jobs/${encodeURIComponent(requestId)}`}
            >
              الرجوع للتقدم
            </Link>
          </div>
        )}
        <p className="questions-request-id">
          معرّف الطلب: <span dir="ltr">{requestId}</span>
        </p>
      </section>
    </main>
  );
}
