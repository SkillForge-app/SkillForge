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
          throw new Error("ماقدرناش نحمّل أسئلة الطلب.");
        }

        if (result.data.status !== "needs_input" || result.data.questions.length === 0) {
          router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
          return;
        }
        setQuestions(result.data.questions);
      } catch (loadError) {
        if (loadError instanceof DOMException && loadError.name === "AbortError") return;
        setError(loadError instanceof Error ? loadError.message : "ماقدرناش نحمّل أسئلة الطلب.");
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
        throw new Error("ماقدرناش نبعت الإجابات. راجعها وحاول تاني.");
      }
      router.replace(`/skills/jobs/${encodeURIComponent(requestId)}`);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "ماقدرناش نبعت الإجابات.");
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
                    <h2>{question.text}</h2>
                    <p>{aboutLabels[question.about]}</p>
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
                <ArrowRight size={16} /> حالة الطلب
              </Link>
              <button
                className="questions-continue"
                type="button"
                onClick={submitAnswers}
                disabled={submitting}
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

