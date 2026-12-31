"use client";

import { useEffect, useId, useRef } from "react";
import type { ReactNode, RefObject } from "react";
import { ShieldAlert } from "lucide-react";
import type { ErrorText } from "@/lib/api/errors";

/**
 * Move keyboard and screen-reader focus to an error when it appears, and scroll it into view.
 * The element needs tabIndex={-1}. `key` changes each time a new error is shown.
 */
export function useFocusWhenShown<T extends HTMLElement>(key: unknown): RefObject<T | null> {
  const ref = useRef<T>(null);
  useEffect(() => {
    const element = ref.current;
    if (!key || !element) return;
    element.focus({ preventScroll: true });
    if (typeof element.scrollIntoView === "function") {
      const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      element.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
    }
  }, [key]);
  return ref;
}

/**
 * Shown when the safety screen refused a request, its answers, or a skill spec. It says what
 * was blocked, why (the category), and what we can help with instead. It never offers a retry.
 */
export default function SafetyBlockPanel({
  text,
  actions,
  panelRef,
}: {
  text: ErrorText;
  actions?: ReactNode;
  panelRef?: RefObject<HTMLDivElement | null>;
}) {
  const titleId = useId();
  return (
    <div
      className="safety-block-panel"
      role="alert"
      aria-labelledby={titleId}
      tabIndex={-1}
      ref={panelRef}
      data-testid="safety-block-panel"
    >
      <span className="safety-block-icon" aria-hidden="true">
        <ShieldAlert size={21} />
      </span>
      <div className="safety-block-copy">
        <h2 id={titleId}>{text.title}</h2>
        <p>{text.message}</p>
        {text.helpWith ? <p className="safety-block-help">{text.helpWith}</p> : null}
        {text.hint ? <p className="safety-block-hint">{text.hint}</p> : null}
        {actions ? <div className="safety-block-actions">{actions}</div> : null}
      </div>
    </div>
  );
}
