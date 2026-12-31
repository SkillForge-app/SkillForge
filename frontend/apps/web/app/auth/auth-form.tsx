"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { GitBranch, LockKeyhole, Mail, Sparkles } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import { createApiClient, saveAccessToken } from "@/lib/api/client";
import { authApi } from "@/lib/api/auth";

type AuthMode = "sign-in" | "sign-up";
const api = authApi(createApiClient());

function errorMessage(error: unknown) {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail?: unknown }).detail;
    if (typeof detail === "string") {
      const normalized = detail.toLowerCase();
      if (
        normalized.includes("invalid credentials") ||
        normalized.includes("incorrect password") ||
        normalized.includes("invalid email or password") ||
        normalized === "unauthorized"
      ) {
        return "البريد الإلكتروني أو كلمة المرور غير صحيحة.";
      }
      return detail;
    }
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) =>
        item && typeof item === "object" && "msg" in item && typeof item.msg === "string"
          ? [item.msg]
          : [],
      );
      if (messages.length) return messages.join(". ");
    }
  }
  return "تعذر إكمال العملية. راجع البيانات وحاول مرة أخرى.";
}

export default function AuthForm({ mode }: { mode: AuthMode }) {
  const router = useRouter();
  const [showPassword, setShowPassword] = useState(false);
  const [notice, setNotice] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const isSignUp = mode === "sign-up";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;

    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    setSubmitting(true);
    setNotice("");

    try {
      const result = isSignUp
        ? await api.register({
            email,
            password,
            full_name: String(form.get("full_name") ?? "").trim(),
          })
        : await api.login({ email, password });

      if (result.error || !result.data || !result.response.ok) {
        setNotice(errorMessage(result.error));
        return;
      }

      saveAccessToken(result.data.token.access_token);
      router.replace("/skills/new");
      router.refresh();
    } catch {
      setNotice("تعذر الاتصال بالخدمة. تحقق من الاتصال وحاول مرة أخرى.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-page" dir="rtl">
      <header className="auth-topbar">
        <Link className="auth-brand" href="/" aria-label="SkillForge — الرئيسية">
          <span className="auth-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="auth-home-link" href="/">
          العودة للرئيسية
        </Link>
      </header>

      <main className="auth-layout">
        <section className="auth-panel" aria-labelledby="auth-title">
          <div className="auth-mobile-symbol" aria-hidden="true">
            <Sparkles size={20} />
          </div>
          <span className="auth-eyebrow">مساحة عملك في SkillForge</span>
          <h1 id="auth-title">{isSignUp ? "أنشئ حسابك" : "أهلًا بعودتك"}</h1>
          <p className="auth-intro">
            {isSignUp
              ? "أنشئ حسابًا عشان تحفظ مهاراتك وتتابع شغلك."
              : "سجّل دخولك عشان تكمل بناء مهاراتك."}
          </p>

          <div className="auth-oauth-list" aria-label="خيارات تسجيل الدخول الاجتماعي">
            <button className="auth-oauth-button" type="button" disabled>
              <GitBranch size={18} />
              <span>{isSignUp ? "المتابعة" : "تسجيل الدخول"} باستخدام GitHub</span>
            </button>
            <button className="auth-oauth-button" type="button" disabled>
              <span className="auth-google-mark" aria-hidden="true">
                G
              </span>
              <span>{isSignUp ? "المتابعة" : "تسجيل الدخول"} باستخدام Google</span>
            </button>
          </div>

          <p className="auth-provider-note">
            تسجيل الدخول عبر GitHub وGoogle هيتفعّل بعد ربط خدمة الحسابات.
          </p>

          <div className="auth-divider">
            <span>أو باستخدام البريد الإلكتروني</span>
          </div>

          <form className="auth-form" onSubmit={handleSubmit}>
            {isSignUp && (
              <>
                <label className="auth-label" htmlFor="auth-full-name">
                  الاسم الكامل
                </label>
                <span className="auth-input-wrap">
                  <input
                    id="auth-full-name"
                    name="full_name"
                    type="text"
                    autoComplete="name"
                    minLength={2}
                    maxLength={100}
                    required
                  />
                </span>
              </>
            )}
            <label className="auth-label" htmlFor="auth-email">
              البريد الإلكتروني
            </label>
            <span className="auth-input-wrap">
              <Mail size={17} aria-hidden="true" />
              <input
                id="auth-email"
                name="email"
                type="email"
                autoComplete="email"
                placeholder="name@example.com"
                required
              />
            </span>

            <div className="auth-password-heading">
              <label className="auth-label" htmlFor="auth-password">
                كلمة المرور
              </label>
              {isSignUp && <span>استخدم كلمة مرور يسهل عليك تذكرها</span>}
            </div>
            <span className="auth-input-wrap">
              <LockKeyhole size={17} aria-hidden="true" />
              <input
                id="auth-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete={isSignUp ? "new-password" : "current-password"}
                placeholder="••••••••"
                minLength={isSignUp ? 12 : 1}
                maxLength={128}
                required
              />
              <button
                className="auth-password-toggle"
                type="button"
                aria-label={showPassword ? "إخفاء كلمة المرور" : "إظهار كلمة المرور"}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((value) => !value)}
              >
                {showPassword ? "إخفاء" : "إظهار"}
              </button>
            </span>

            <button className="auth-submit" type="submit" disabled={submitting}>
              {submitting ? "جارٍ الإرسال…" : isSignUp ? "إنشاء حساب" : "تسجيل الدخول"}
            </button>
          </form>

          {notice && (
            <AutoDir as="p" className="auth-status" role="status" aria-live="polite">
              {notice}
            </AutoDir>
          )}

          <p className="auth-switch">
            {isSignUp ? "عندك حساب بالفعل؟" : "لسه ماعندكش حساب؟"}{" "}
            <Link href={isSignUp ? "/auth/sign-in" : "/auth/sign-up"}>
              {isSignUp ? "سجّل دخولك" : "أنشئ حسابًا"}
            </Link>
          </p>
          <p className="auth-terms">بالمتابعة، أنت توافق على شروط الاستخدام وسياسة الخصوصية.</p>
        </section>

        <aside className="auth-aside">
          <div className="auth-aside-symbol">
            <Sparkles size={24} strokeWidth={1.7} />
          </div>
          <p className="auth-aside-kicker">SkillForge</p>
          <h2>خبرتك تتحول لمهارات تساعدك كل يوم.</h2>
          <p>ابنِ مهارات قابلة لإعادة الاستخدام، وراجعها قبل ما تستخدمها مع أدواتك المفضلة.</p>
          <div className="auth-aside-rule" />
          <span>مساحة واحدة لمهارات Claude Code وCodex.</span>
        </aside>
      </main>

      <footer className="auth-footer">
        <span>SkillForge</span>
        <span>مهارات واضحة. استخدام أسهل.</span>
      </footer>
    </div>
  );
}
