"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, Sparkles, TriangleAlert, UserRound } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import LanguageToggle from "@/components/language-toggle";
import { authApi, type CurrentUser } from "@/lib/api/auth";
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine, type ApiErrorInfo } from "@/lib/api/errors";
import { useI18n } from "@/lib/i18n/client";
import { intlLocale } from "@/lib/i18n/config";

const api = authApi(createApiClient());

/** How the account confirms the delete: its password, or its email for GitHub or Google only. */
type Method = "password" | "email";

/**
 * Why the form changed method: the Backend said this account confirms the other way
 * (confirmation_mismatch: no password; password_incorrect after an email: it has one).
 */
type Switched = "toEmail" | "toPassword" | null;

export default function AccountPage() {
  const router = useRouter();
  const { t, locale } = useI18n();
  const [user, setUser] = useState<CurrentUser | null>(null);
  // The failure, not its text, so the message follows a language switch.
  const [loadFailure, setLoadFailure] = useState<ApiErrorInfo | null>(null);
  const [attempt, setAttempt] = useState(0);

  const [method, setMethod] = useState<Method>("password");
  const [confirmation, setConfirmation] = useState("");
  const [understood, setUnderstood] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [deleteFailure, setDeleteFailure] = useState<ApiErrorInfo | null>(null);
  const [switched, setSwitched] = useState<Switched>(null);
  const [deleted, setDeleted] = useState(false);
  const doneRef = useRef<HTMLHeadingElement>(null);
  const confirmRef = useRef<HTMLInputElement>(null);
  const ids = useId();

  const dateFormat = useMemo(
    () => new Intl.DateTimeFormat(intlLocale[locale], { dateStyle: "medium" }),
    [locale],
  );

  function toSignIn() {
    clearAccessToken();
    router.replace("/auth/sign-in");
  }

  useEffect(() => {
    if (!getAccessToken()) {
      router.replace("/auth/sign-in");
      return;
    }
    const controller = new AbortController();
    api.me(controller.signal).then(
      ({ data, error, response }) => {
        if (controller.signal.aborted) return;
        if (response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return;
        }
        if (!response.ok || error || !data) {
          setLoadFailure(classifyApiError(response, error));
          return;
        }
        setUser(data);
      },
      (caught: unknown) => {
        if (!controller.signal.aborted) setLoadFailure(classifyThrown(caught));
      },
    );
    return () => controller.abort();
  }, [router, attempt]);

  useEffect(() => {
    if (deleted) doneRef.current?.focus();
  }, [deleted]);

  function retry() {
    setLoadFailure(null);
    setAttempt((value) => value + 1);
  }

  function chooseMethod(next: Method) {
    setMethod(next);
    setConfirmation("");
    setSwitched(null);
    setDeleteFailure(null);
  }

  async function handleDelete(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || !understood || !confirmation) return;
    setSubmitting(true);
    setDeleteFailure(null);
    setSwitched(null);
    try {
      const body =
        method === "password" ? { password: confirmation } : { confirm_email: confirmation };
      const { error, response } = await api.deleteMe(body);
      if (response.ok) {
        clearAccessToken();
        setDeleted(true);
        return;
      }
      if (response.status === 401) {
        toSignIn();
        return;
      }
      const info = classifyApiError(response, error);
      // The account confirms the other way: switch the field rather than show a wrong error.
      if (method === "password" && info.errorCode === "confirmation_mismatch") {
        setMethod("email");
        setConfirmation("");
        setSwitched("toEmail");
        confirmRef.current?.focus();
        return;
      }
      if (method === "email" && info.errorCode === "password_incorrect") {
        setMethod("password");
        setConfirmation("");
        setSwitched("toPassword");
        confirmRef.current?.focus();
        return;
      }
      setDeleteFailure(info);
    } catch (caught) {
      setDeleteFailure(classifyThrown(caught));
    } finally {
      setSubmitting(false);
    }
  }

  const hintId = `${ids}-hint`;
  const switchedId = `${ids}-switched`;
  const errorId = `${ids}-error`;
  const deleteError = deleteFailure ? errorLine(deleteFailure, "delete_account", { locale }) : "";

  return (
    <main className="my-skills-page account-page">
      <header className="my-skills-topbar">
        <div className="topbar-actions">
          <Link className="my-skills-back" href="/">
            <ArrowLeft size={17} className="flip-rtl" /> {t("account.home")}
          </Link>
          <LanguageToggle />
        </div>
        <Link className="my-skills-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="my-skills-brand-mark">
            <Sparkles size={17} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
      </header>

      <section
        className="my-skills-content account-content"
        aria-labelledby="account-title"
        aria-busy={!user && !loadFailure && !deleted}
      >
        <div className="my-skills-heading">
          <div>
            <span className="my-skills-eyebrow">
              <UserRound size={15} /> {t("account.eyebrow")}
            </span>
            <h1 id="account-title">{t("account.title")}</h1>
            <p>{t("account.lead")}</p>
          </div>
        </div>

        {deleted ? (
          <div className="account-panel account-done" role="status">
            <h2 ref={doneRef} tabIndex={-1}>
              {t("account.delete.done")}
            </h2>
            <p>{t("account.delete.doneText")}</p>
            <Link href="/">{t("account.delete.toHome")}</Link>
          </div>
        ) : loadFailure ? (
          <div className="account-panel" role="alert">
            <p>{errorLine(loadFailure, "load_account", { locale })}</p>
            <button className="account-secondary" type="button" onClick={retry}>
              {t("account.retry")}
            </button>
          </div>
        ) : !user ? (
          <div className="account-panel" role="status">
            <p>{t("account.loading")}</p>
          </div>
        ) : (
          <>
            <section className="account-panel" aria-labelledby="account-details-title">
              <h2 id="account-details-title">{t("account.details")}</h2>
              <dl className="account-details">
                <div>
                  <dt>{t("account.name")}</dt>
                  <AutoDir as="dd">{user.full_name}</AutoDir>
                </div>
                <div>
                  <dt>{t("account.email")}</dt>
                  <dd dir="ltr">{user.email}</dd>
                </div>
                <div>
                  <dt>{t("account.memberSince")}</dt>
                  <dd>{dateFormat.format(new Date(user.created_at))}</dd>
                </div>
              </dl>
            </section>

            <section
              className="account-panel account-danger"
              aria-labelledby="account-delete-title"
            >
              <h2 id="account-delete-title">
                <TriangleAlert size={18} aria-hidden="true" /> {t("account.delete.title")}
              </h2>
              <p>{t("account.delete.intro")}</p>
              <ul className="account-effects">
                <li>{t("account.delete.removed")}</li>
                <li>{t("account.delete.kept")}</li>
              </ul>

              <form className="account-form" onSubmit={handleDelete}>
                <fieldset className="account-methods">
                  <legend>{t("account.delete.method")}</legend>
                  <label>
                    <input
                      type="radio"
                      name="method"
                      value="password"
                      checked={method === "password"}
                      onChange={() => chooseMethod("password")}
                    />
                    {t("account.delete.methodPassword")}
                  </label>
                  <label>
                    <input
                      type="radio"
                      name="method"
                      value="email"
                      checked={method === "email"}
                      onChange={() => chooseMethod("email")}
                    />
                    {t("account.delete.methodEmail")}
                  </label>
                </fieldset>

                <div className="account-field">
                  <label htmlFor={`${ids}-confirm`}>
                    {method === "password"
                      ? t("account.delete.password")
                      : t("account.delete.email")}
                  </label>
                  <input
                    ref={confirmRef}
                    id={`${ids}-confirm`}
                    name={method === "password" ? "password" : "confirm_email"}
                    type={method === "password" ? "password" : "email"}
                    dir="ltr"
                    autoComplete={method === "password" ? "current-password" : "off"}
                    required
                    maxLength={method === "password" ? 128 : 320}
                    value={confirmation}
                    onChange={(event) => setConfirmation(event.target.value)}
                    aria-invalid={deleteFailure?.status === 403 ? true : undefined}
                    aria-describedby={[
                      hintId,
                      switched ? switchedId : "",
                      deleteError ? errorId : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                  />
                  <small id={hintId}>
                    {method === "password"
                      ? t("account.delete.passwordHint")
                      : t("account.delete.emailHint")}
                  </small>
                  {switched && (
                    <p className="account-switched" id={switchedId} role="status">
                      {switched === "toEmail"
                        ? t("account.delete.switchedToEmail")
                        : t("account.delete.switchedToPassword")}
                    </p>
                  )}
                </div>

                <label className="account-understand">
                  <input
                    type="checkbox"
                    required
                    checked={understood}
                    onChange={(event) => setUnderstood(event.target.checked)}
                  />
                  {t("account.delete.understand")}
                </label>

                {deleteError && (
                  <p className="account-error" id={errorId} role="alert">
                    {deleteError}
                  </p>
                )}

                <button className="account-delete-button" type="submit" disabled={submitting}>
                  {submitting ? t("account.delete.submitting") : t("account.delete.submit")}
                </button>
              </form>
            </section>
          </>
        )}
      </section>
    </main>
  );
}
