"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";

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

  if (!visible) return null;

  return (
    <aside className="cookie-consent" role="region" aria-label="اختيار ملفات الارتباط">
      <p>
        لا تُحمّل الواجهة حاليًا أدوات تحليلات اختيارية. نحفظ تفضيلك في مساحة تخزين المتصفح، أما
        ملفات ارتباط الحساب فتحتاج تأكيدًا من Backend.{" "}
        <Link href="/privacy">اقرأ سياسة الخصوصية</Link>
      </p>
      <div className="cookie-consent-actions">
        <button type="button" onClick={() => chooseCookiePreference("rejected")}>
          رفض الاختيارية
        </button>
        <button
          type="button"
          className="cookie-consent-primary"
          onClick={() => chooseCookiePreference("accepted")}
        >
          موافقة
        </button>
      </div>
    </aside>
  );
}

export function CookiePreferencesButton() {
  return (
    <button className="cookie-preferences-button" type="button" onClick={openCookieSettings}>
      مراجعة تفضيلات ملفات الارتباط
    </button>
  );
}
