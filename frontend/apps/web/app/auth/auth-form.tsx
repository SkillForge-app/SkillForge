"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { GitBranch, LockKeyhole, Mail, Sparkles } from "lucide-react";
import { createApiClient, saveAccessToken } from "@/lib/api/client";
import { authApi } from "@/lib/api/auth";

type AuthMode = "sign-in" | "sign-up";
const api = authApi(createApiClient());

function errorMessage(error: unknown) {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) =>
        item && typeof item === "object" && "msg" in item && typeof item.msg === "string"
          ? [item.msg]
          : [],
      );
      if (messages.length) return messages.join(". ");
    }
  }
  return "ØªØ¹Ø°Ø± Ø¥ÙƒÙ…Ø§Ù„ Ø§Ù„Ø¹Ù…Ù„ÙŠØ©. Ø±Ø§Ø¬Ø¹ Ø§Ù„Ø¨ÙŠØ§Ù†Ø§Øª ÙˆØ­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰.";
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
      setNotice("ØªØ¹Ø°Ø± Ø§Ù„Ø§ØªØµØ§Ù„ Ø¨Ø§Ù„Ø®Ø¯Ù…Ø©. ØªØ­Ù‚Ù‚ Ù…Ù† Ø§Ù„Ø§ØªØµØ§Ù„ ÙˆØ­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-page" dir="rtl">
      <header className="auth-topbar">
        <Link className="auth-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="auth-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="auth-home-link" href="/">
          Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ø±Ø¦ÙŠØ³ÙŠØ©
        </Link>
      </header>

      <main className="auth-layout">
        <section className="auth-panel" aria-labelledby="auth-title">
          <div className="auth-mobile-symbol" aria-hidden="true">
            <Sparkles size={20} />
          </div>
          <span className="auth-eyebrow">Ù…Ø³Ø§Ø­Ø© Ø¹Ù…Ù„Ùƒ ÙÙŠ SkillForge</span>
          <h1 id="auth-title">{isSignUp ? "Ø£Ù†Ø´Ø¦ Ø­Ø³Ø§Ø¨Ùƒ" : "Ø£Ù‡Ù„Ù‹Ø§ Ø¨Ø¹ÙˆØ¯ØªÙƒ"}</h1>
          <p className="auth-intro">
            {isSignUp
              ? "Ø£Ù†Ø´Ø¦ Ø­Ø³Ø§Ø¨Ù‹Ø§ Ø¹Ø´Ø§Ù† ØªØ­ÙØ¸ Ù…Ù‡Ø§Ø±Ø§ØªÙƒ ÙˆØªØªØ§Ø¨Ø¹ Ø´ØºÙ„Ùƒ."
              : "Ø³Ø¬Ù‘Ù„ Ø¯Ø®ÙˆÙ„Ùƒ Ø¹Ø´Ø§Ù† ØªÙƒÙ…Ù„ Ø¨Ù†Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø§ØªÙƒ."}
          </p>

          <div className="auth-oauth-list" aria-label="Ø®ÙŠØ§Ø±Ø§Øª ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„ Ø§Ù„Ø§Ø¬ØªÙ…Ø§Ø¹ÙŠ">
            <button className="auth-oauth-button" type="button" disabled>
              <GitBranch size={18} />
              <span>{isSignUp ? "Ø§Ù„Ù…ØªØ§Ø¨Ø¹Ø©" : "ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„"} Ø¨Ø§Ø³ØªØ®Ø¯Ø§Ù… GitHub</span>
            </button>
            <button className="auth-oauth-button" type="button" disabled>
              <span className="auth-google-mark" aria-hidden="true">
                G
              </span>
              <span>{isSignUp ? "Ø§Ù„Ù…ØªØ§Ø¨Ø¹Ø©" : "ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„"} Ø¨Ø§Ø³ØªØ®Ø¯Ø§Ù… Google</span>
            </button>
          </div>

          <p className="auth-provider-note">
            ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„ Ø¹Ø¨Ø± GitHub ÙˆGoogle Ù‡ÙŠØªÙØ¹Ù‘Ù„ Ø¨Ø¹Ø¯ Ø±Ø¨Ø· Ø®Ø¯Ù…Ø© Ø§Ù„Ø­Ø³Ø§Ø¨Ø§Øª.
          </p>

          <div className="auth-divider">
            <span>Ø£Ùˆ Ø¨Ø§Ø³ØªØ®Ø¯Ø§Ù… Ø§Ù„Ø¨Ø±ÙŠØ¯ Ø§Ù„Ø¥Ù„ÙƒØªØ±ÙˆÙ†ÙŠ</span>
          </div>

          <form className="auth-form" onSubmit={handleSubmit}>
            {isSignUp && (
              <>
                <label className="auth-label" htmlFor="auth-full-name">
                  Ø§Ù„Ø§Ø³Ù… Ø§Ù„ÙƒØ§Ù…Ù„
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
              Ø§Ù„Ø¨Ø±ÙŠØ¯ Ø§Ù„Ø¥Ù„ÙƒØªØ±ÙˆÙ†ÙŠ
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
                ÙƒÙ„Ù…Ø© Ø§Ù„Ù…Ø±ÙˆØ±
              </label>
              {isSignUp && <span>Ø§Ø³ØªØ®Ø¯Ù… ÙƒÙ„Ù…Ø© Ù…Ø±ÙˆØ± ÙŠØ³Ù‡Ù„ Ø¹Ù„ÙŠÙƒ ØªØ°ÙƒØ±Ù‡Ø§</span>}
            </div>
            <span className="auth-input-wrap">
              <LockKeyhole size={17} aria-hidden="true" />
              <input
                id="auth-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete={isSignUp ? "new-password" : "current-password"}
                placeholder="â€¢â€¢â€¢â€¢â€¢â€¢â€¢â€¢"
                minLength={isSignUp ? 12 : 1}
                maxLength={128}
                required
              />
              <button
                className="auth-password-toggle"
                type="button"
                aria-label={showPassword ? "Ø¥Ø®ÙØ§Ø¡ ÙƒÙ„Ù…Ø© Ø§Ù„Ù…Ø±ÙˆØ±" : "Ø¥Ø¸Ù‡Ø§Ø± ÙƒÙ„Ù…Ø© Ø§Ù„Ù…Ø±ÙˆØ±"}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((value) => !value)}
              >
                {showPassword ? "Ø¥Ø®ÙØ§Ø¡" : "Ø¥Ø¸Ù‡Ø§Ø±"}
              </button>
            </span>

            <button className="auth-submit" type="submit" disabled={submitting}>
              {submitting ? "Ø¬Ø§Ø±Ù Ø§Ù„Ø¥Ø±Ø³Ø§Ù„â€¦" : isSignUp ? "Ø¥Ù†Ø´Ø§Ø¡ Ø­Ø³Ø§Ø¨" : "ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„"}
            </button>
          </form>

          {notice && (
            <p className="auth-status" role="status" aria-live="polite">
              {notice}
            </p>
          )}

          <p className="auth-switch">
            {isSignUp ? "Ø¹Ù†Ø¯Ùƒ Ø­Ø³Ø§Ø¨ Ø¨Ø§Ù„ÙØ¹Ù„ØŸ" : "Ù„Ø³Ù‡ Ù…Ø§Ø¹Ù†Ø¯ÙƒØ´ Ø­Ø³Ø§Ø¨ØŸ"}{" "}
            <Link href={isSignUp ? "/auth/sign-in" : "/auth/sign-up"}>
              {isSignUp ? "Ø³Ø¬Ù‘Ù„ Ø¯Ø®ÙˆÙ„Ùƒ" : "Ø£Ù†Ø´Ø¦ Ø­Ø³Ø§Ø¨Ù‹Ø§"}
            </Link>
          </p>
          <p className="auth-terms">Ø¨Ø§Ù„Ù…ØªØ§Ø¨Ø¹Ø©ØŒ Ø£Ù†Øª ØªÙˆØ§ÙÙ‚ Ø¹Ù„Ù‰ Ø´Ø±ÙˆØ· Ø§Ù„Ø§Ø³ØªØ®Ø¯Ø§Ù… ÙˆØ³ÙŠØ§Ø³Ø© Ø§Ù„Ø®ØµÙˆØµÙŠØ©.</p>
        </section>

        <aside className="auth-aside">
          <div className="auth-aside-symbol">
            <Sparkles size={24} strokeWidth={1.7} />
          </div>
          <p className="auth-aside-kicker">SkillForge</p>
          <h2>Ø®Ø¨Ø±ØªÙƒ ØªØªØ­ÙˆÙ„ Ù„Ù…Ù‡Ø§Ø±Ø§Øª ØªØ³Ø§Ø¹Ø¯Ùƒ ÙƒÙ„ ÙŠÙˆÙ….</h2>
          <p>Ø§Ø¨Ù†Ù Ù…Ù‡Ø§Ø±Ø§Øª Ù‚Ø§Ø¨Ù„Ø© Ù„Ø¥Ø¹Ø§Ø¯Ø© Ø§Ù„Ø§Ø³ØªØ®Ø¯Ø§Ù…ØŒ ÙˆØ±Ø§Ø¬Ø¹Ù‡Ø§ Ù‚Ø¨Ù„ Ù…Ø§ ØªØ³ØªØ®Ø¯Ù…Ù‡Ø§ Ù…Ø¹ Ø£Ø¯ÙˆØ§ØªÙƒ Ø§Ù„Ù…ÙØ¶Ù„Ø©.</p>
          <div className="auth-aside-rule" />
          <span>Ù…Ø³Ø§Ø­Ø© ÙˆØ§Ø­Ø¯Ø© Ù„Ù…Ù‡Ø§Ø±Ø§Øª Claude Code ÙˆCodex.</span>
        </aside>
      </main>

      <footer className="auth-footer">
        <span>SkillForge</span>
        <span>Ù…Ù‡Ø§Ø±Ø§Øª ÙˆØ§Ø¶Ø­Ø©. Ø§Ø³ØªØ®Ø¯Ø§Ù… Ø£Ø³Ù‡Ù„.</span>
      </footer>
    </div>
  );
}

