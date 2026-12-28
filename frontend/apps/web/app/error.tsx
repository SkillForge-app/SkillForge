"use client";

import Link from "next/link";

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main className="route-state-page" dir="rtl">
      <section className="route-state-card" role="alert">
        <span className="route-state-icon route-state-icon-error" aria-hidden="true">
          !
        </span>
        <p className="route-state-eyebrow">Ø­ØµÙ„Øª Ù…Ø´ÙƒÙ„Ø©</p>
        <h1>Ø§Ù„ØµÙØ­Ø© Ù…Ø§Ù‚Ø¯Ø±ØªØ´ ØªÙƒÙ…Ù„ Ø§Ù„ØªØ­Ù…ÙŠÙ„</h1>
        <p className="route-state-description">
          Ø¬Ø±Ù‘Ø¨ ØªØ§Ù†ÙŠ. Ù„Ùˆ Ø§Ù„Ù…Ø´ÙƒÙ„Ø© Ù…Ø³ØªÙ…Ø±Ø©ØŒ Ø§Ø±Ø¬Ø¹ Ù„Ù„Ø±Ø¦ÙŠØ³ÙŠØ© ÙˆØ­Ø§ÙˆÙ„ ØªÙØªØ­ Ø§Ù„ØµÙØ­Ø© Ù…Ù† Ø¬Ø¯ÙŠØ¯.
        </p>
        {error.digest && (
          <p className="route-state-reference">
            Ø±Ù…Ø² Ø§Ù„Ø®Ø·Ø£: <code>{error.digest}</code>
          </p>
        )}
        <div className="route-state-actions">
          <button type="button" onClick={reset}>
            Ø­Ø§ÙˆÙ„ Ù…Ø±Ø© ØªØ§Ù†ÙŠØ©
          </button>
          <Link href="/">Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ø±Ø¦ÙŠØ³ÙŠØ©</Link>
        </div>
      </section>
    </main>
  );
}

