"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

const cookieChoiceKey = "skillforge-cookie-choice";
const cookieSettingsEvent = "skillforge:open-cookie-settings";

export default function CookieConsent() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const openSettings = () => setVisible(true);
    window.addEventListener(cookieSettingsEvent, openSettings);

    try {
      setVisible(window.localStorage.getItem(cookieChoiceKey) === null);
    } catch {
      // Keep consent controls available if browser storage is disabled.
      setVisible(true);
    }

    return () => window.removeEventListener(cookieSettingsEvent, openSettings);
  }, []);

  function choose(choice: "accepted" | "rejected") {
    try {
      window.localStorage.setItem(cookieChoiceKey, choice);
    } catch {
      // The choice still applies for this page session when it cannot persist.
    }
    setVisible(false);
  }

  if (!visible) return null;

  return (
    <aside className="cookie-consent" role="region" aria-label="اختيار ملفات الارتباط">
      <p>
        لا تُحمّل الواجهة حاليًا أدوات تحليلات اختيارية. نحفظ تفضيلك في مساحة تخزين المتصفح، أما
        ملفات ارتباط الحساب فتحتاج تأكيدًا من Backend.{" "}
        <Link href="/privacy">اقرأ سياسة الخصوصية</Link>
      </p>
      <div className="cookie-consent-actions">
        <button type="button" onClick={() => choose("rejected")}>
          رفض الاختيارية
        </button>
        <button type="button" className="cookie-consent-primary" onClick={() => choose("accepted")}>
          موافقة
        </button>
      </div>
    </aside>
  );
}

export function CookiePreferencesButton() {
  return (
    <button
      className="cookie-preferences-button"
      type="button"
      onClick={() => window.dispatchEvent(new Event(cookieSettingsEvent))}
    >
      مراجعة تفضيلات ملفات الارتباط
    </button>
  );
}
