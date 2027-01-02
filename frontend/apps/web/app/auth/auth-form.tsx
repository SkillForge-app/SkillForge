"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { GitBranch, LockKeyhole, Mail, Sparkles } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import LanguageToggle from "@/components/language-toggle";
import { createApiClient, saveAccessToken } from "@/lib/api/client";
import { authApi } from "@/lib/api/auth";
import { classifyApiError, errorLine, type ApiErrorInfo } from "@/lib/api/errors";
import { useI18n } from "@/lib/i18n/client";

type AuthMode = "sign-in" | "sign-up";
const api = authApi(createApiClient());

/** What went wrong, not its text, so the message follows a language switch. */
type Notice =
  | { kind: "badCredentials" | "failed" | "network" }
  | { kind: "detail"; text: string }
  // P1-1: too many attempts (429, with the wait) or the limit service down (503), from errors.ts.
  | { kind: "api"; info: ApiErrorInfo };

/** A Backend detail we recognise becomes our own text; another string detail is shown as is. */
function errorNotice(error: unknown): Notice {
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
        return { kind: "badCredentials" };
      }
      return { kind: "detail", text: detail };
    }
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) =>
        item && typeof item === "object" && "msg" in item && typeof item.msg === "string"
          ? [item.msg]
          : [],
      );
      if (messages.length) return { kind: "detail", text: messages.join(". ") };
    }
  }
  return { kind: "failed" };
}

export default function AuthForm({ mode }: { mode: AuthMode }) {
  const router = useRouter();
  const { t, locale } = useI18n();
  const [showPassword, setShowPassword] = useState(false);
  const [failure, setFailure] = useState<Notice | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const isSignUp = mode === "sign-up";
  const notice = !failure
    ? ""
    : failure.kind === "detail"
      ? failure.text
      : failure.kind === "api"
        ? errorLine(failure.info, isSignUp ? "sign_up" : "sign_in", { locale })
        : t(`auth.${failure.kind}`);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;

    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    setSubmitting(true);
    setFailure(null);

    try {
      const result = isSignUp
        ? await api.register({
            email,
            password,
            full_name: String(form.get("full_name") ?? "").trim(),
          })
        : await api.login({ email, password });

      if (result.error || !result.data || !result.response.ok) {
        const info = classifyApiError(result.response, result.error);
        setFailure(
          info.kind === "rate_limited" || info.kind === "unavailable"
            ? { kind: "api", info }
            : errorNotice(result.error),
        );
        return;
      }

      saveAccessToken(result.data.token.access_token);
      router.replace("/skills/new");
      router.refresh();
    } catch {
      setFailure({ kind: "network" });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-page">
      <header className="auth-topbar">
        <Link className="auth-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="auth-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="topbar-actions">
          <LanguageToggle />
          <Link className="auth-home-link" href="/">
            {t("auth.back")}
          </Link>
        </div>
      </header>

      <main className="auth-layout">
        <section className="auth-panel" aria-labelledby="auth-title">
          <div className="auth-mobile-symbol" aria-hidden="true">
            <Sparkles size={20} />
          </div>
          <span className="auth-eyebrow">{t("auth.eyebrow")}</span>
          <h1 id="auth-title">{isSignUp ? t("auth.signUpTitle") : t("auth.signInTitle")}</h1>
          <p className="auth-intro">{isSignUp ? t("auth.signUpIntro") : t("auth.signInIntro")}</p>

          <div className="auth-oauth-list" aria-label={t("auth.oauthLabel")}>
            <button className="auth-oauth-button" type="button" disabled>
              <GitBranch size={18} />
              <span>
                {t(isSignUp ? "auth.oauthSignUp" : "auth.oauthSignIn", { provider: "GitHub" })}
              </span>
            </button>
            <button className="auth-oauth-button" type="button" disabled>
              <span className="auth-google-mark" aria-hidden="true">
                G
              </span>
              <span>
                {t(isSignUp ? "auth.oauthSignUp" : "auth.oauthSignIn", { provider: "Google" })}
              </span>
            </button>
          </div>

          <p className="auth-provider-note">{t("auth.providerNote")}</p>

          <div className="auth-divider">
            <span>{t("auth.divider")}</span>
          </div>

          <form className="auth-form" onSubmit={handleSubmit}>
            {isSignUp && (
              <>
                <label className="auth-label" htmlFor="auth-full-name">
                  {t("auth.fullName")}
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
              {t("auth.email")}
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
                {t("auth.password")}
              </label>
              {isSignUp && <span>{t("auth.passwordHint")}</span>}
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
                aria-label={
                  showPassword ? t("auth.hidePasswordLabel") : t("auth.showPasswordLabel")
                }
                aria-pressed={showPassword}
                onClick={() => setShowPassword((value) => !value)}
              >
                {showPassword ? t("auth.hide") : t("auth.show")}
              </button>
            </span>

            <button className="auth-submit" type="submit" disabled={submitting}>
              {submitting
                ? t("auth.submitting")
                : isSignUp
                  ? t("auth.signUpSubmit")
                  : t("auth.signInSubmit")}
            </button>
          </form>

          {notice && (
            <AutoDir as="p" className="auth-status" role="status" aria-live="polite">
              {notice}
            </AutoDir>
          )}

          <p className="auth-switch">
            {isSignUp ? t("auth.haveAccount") : t("auth.noAccount")}{" "}
            <Link href={isSignUp ? "/auth/sign-in" : "/auth/sign-up"}>
              {isSignUp ? t("auth.toSignIn") : t("auth.toSignUp")}
            </Link>
          </p>
          <p className="auth-terms">{t("auth.terms")}</p>
        </section>

        <aside className="auth-aside">
          <div className="auth-aside-symbol">
            <Sparkles size={24} strokeWidth={1.7} />
          </div>
          <p className="auth-aside-kicker">SkillForge</p>
          <h2>{t("auth.asideTitle")}</h2>
          <p>{t("auth.asideText")}</p>
          <div className="auth-aside-rule" />
          <span>{t("auth.asideNote")}</span>
        </aside>
      </main>

      <footer className="auth-footer">
        <span>SkillForge</span>
        <span>{t("auth.footer")}</span>
      </footer>
    </div>
  );
}
