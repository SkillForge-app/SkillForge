"use client";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="ar" dir="rtl">
      <body>
        <main
          style={{
            minHeight: "100vh",
            display: "grid",
            placeItems: "center",
            padding: 24,
            background: "#faf9f6",
            color: "#252521",
            fontFamily: "Arial, sans-serif",
          }}
        >
          <section
            role="alert"
            style={{
              maxWidth: 480,
              padding: 32,
              border: "1px solid #e8e6df",
              borderRadius: 16,
              background: "#fff",
              textAlign: "center",
            }}
          >
            <span
              aria-hidden="true"
              style={{
                display: "grid",
                width: 44,
                height: 44,
                margin: "0 auto 18px",
                placeItems: "center",
                borderRadius: 14,
                background: "#f8e9e5",
                color: "#9c463d",
                fontSize: 22,
                fontWeight: 700,
              }}
            >
              !
            </span>
            <h1 style={{ margin: "0 0 10px", fontSize: 22 }}>Ø­ØµÙ„Øª Ù…Ø´ÙƒÙ„Ø© ÙÙŠ ØªØ­Ù…ÙŠÙ„ SkillForge</h1>
            <p style={{ margin: "0 0 22px", color: "#77756c", lineHeight: 1.8 }}>
              Ø­Ø§ÙˆÙ„ ØªØ­Ù…ÙŠÙ„ Ø§Ù„ØªØ·Ø¨ÙŠÙ‚ Ù…Ø±Ø© ØªØ§Ù†ÙŠØ©. Ù„Ùˆ Ø§Ù„Ù…Ø´ÙƒÙ„Ø© Ù…Ø³ØªÙ…Ø±Ø©ØŒ Ø§Ø±Ø¬Ø¹ Ø¨Ø¹Ø¯ Ø´ÙˆÙŠØ©.
            </p>
            {error.digest && (
              <p style={{ margin: "-10px 0 18px", color: "#68675f", fontSize: 12 }}>
                Ø±Ù…Ø² Ø§Ù„Ø®Ø·Ø£: <code>{error.digest}</code>
              </p>
            )}
            <button
              type="button"
              onClick={reset}
              style={{
                minHeight: 42,
                padding: "0 18px",
                border: 0,
                borderRadius: 9,
                background: "#575a45",
                color: "white",
                font: "inherit",
                cursor: "pointer",
              }}
            >
              Ø¥Ø¹Ø§Ø¯Ø© Ø§Ù„Ù…Ø­Ø§ÙˆÙ„Ø©
            </button>
          </section>
        </main>
      </body>
    </html>
  );
}

