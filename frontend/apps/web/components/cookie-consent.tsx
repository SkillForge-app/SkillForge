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
    <aside className="cookie-consent" role="region" aria-label="Ø§Ø®ØªÙŠØ§Ø± Ù…Ù„ÙØ§Øª Ø§Ù„Ø§Ø±ØªØ¨Ø§Ø·">
      <p>
        Ù„Ø§ ØªÙØ­Ù…Ù‘Ù„ Ø§Ù„ÙˆØ§Ø¬Ù‡Ø© Ø­Ø§Ù„ÙŠÙ‹Ø§ Ø£Ø¯ÙˆØ§Øª ØªØ­Ù„ÙŠÙ„Ø§Øª Ø§Ø®ØªÙŠØ§Ø±ÙŠØ©. Ù†Ø­ÙØ¸ ØªÙØ¶ÙŠÙ„Ùƒ ÙÙŠ Ù…Ø³Ø§Ø­Ø© ØªØ®Ø²ÙŠÙ† Ø§Ù„Ù…ØªØµÙØ­ØŒ Ø£Ù…Ø§
        Ù…Ù„ÙØ§Øª Ø§Ø±ØªØ¨Ø§Ø· Ø§Ù„Ø­Ø³Ø§Ø¨ ÙØªØ­ØªØ§Ø¬ ØªØ£ÙƒÙŠØ¯Ù‹Ø§ Ù…Ù† Backend.{" "}
        <Link href="/privacy">Ø§Ù‚Ø±Ø£ Ø³ÙŠØ§Ø³Ø© Ø§Ù„Ø®ØµÙˆØµÙŠØ©</Link>
      </p>
      <div className="cookie-consent-actions">
        <button type="button" onClick={() => chooseCookiePreference("rejected")}>
          Ø±ÙØ¶ Ø§Ù„Ø§Ø®ØªÙŠØ§Ø±ÙŠØ©
        </button>
        <button type="button" className="cookie-consent-primary" onClick={() => chooseCookiePreference("accepted")}>
          Ù…ÙˆØ§ÙÙ‚Ø©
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
      onClick={openCookieSettings}
    >
      Ù…Ø±Ø§Ø¬Ø¹Ø© ØªÙØ¶ÙŠÙ„Ø§Øª Ù…Ù„ÙØ§Øª Ø§Ù„Ø§Ø±ØªØ¨Ø§Ø·
    </button>
  );
}

