"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";
import { useI18n } from "@/lib/i18n/client";

const cookieChoiceKey = "skillforge-cookie-choice";
const listeners = new Set<() => void>();
let settingsOpen = false;
let fallbackChoice: "accepted" | "rejected" | null = null;

function notify() {
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", notify);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", notify);
  };
}

function getVisibleSnapshot() {
  if (settingsOpen) return true;

  try {
    return window.localStorage.getItem(cookieChoiceKey) === null;
  } catch {
    return fallbackChoice === null;
  }
}

function openCookieSettings() {
  settingsOpen = true;
  notify();
}

function chooseCookiePreference(choice: "accepted" | "rejected") {
  settingsOpen = false;
  fallbackChoice = choice;
  try {
    window.localStorage.setItem(cookieChoiceKey, choice);
  } catch {
    // Keep the choice for this page session when browser storage is disabled.
  }
  notify();
}

export default function CookieConsent() {
  const visible = useSyncExternalStore(subscribe, getVisibleSnapshot, () => false);
  const { t } = useI18n();

  if (!visible) return null;

  return (
    <aside className="cookie-consent" role="region" aria-label={t("cookies.label")}>
      <p>
        {t("cookies.message")} <Link href="/privacy">{t("cookies.privacyLink")}</Link>
      </p>
      <div className="cookie-consent-actions">
        <button type="button" onClick={() => chooseCookiePreference("rejected")}>
          {t("cookies.reject")}
        </button>
        <button
          type="button"
          className="cookie-consent-primary"
          onClick={() => chooseCookiePreference("accepted")}
        >
          {t("cookies.accept")}
        </button>
      </div>
    </aside>
  );
}

export function CookiePreferencesButton() {
  const { t } = useI18n();
  return (
    <button className="cookie-preferences-button" type="button" onClick={openCookieSettings}>
      {t("cookies.reopen")}
    </button>
  );
}
