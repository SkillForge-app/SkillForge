"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  ArrowRight,
  BookOpenCheck,
  Boxes,
  Check,
  Code2,
  Sparkles,
  UserRound,
  Workflow,
} from "lucide-react";
import { createApiClient } from "@/lib/api/client";
import { designRunsApi } from "@/lib/api/design-runs";
import { projectsApi } from "@/lib/api/projects";

const client = createApiClient();
const projectApi = projectsApi(client);
const designRunApi = designRunsApi(client);
const designTargetsKey = (runId: string) => `skillforge_design_targets:${runId}`;

type SkillKind = "role" | "task" | "workflow";
type Platform = "claude_code" | "codex";

const skillKinds: { id: SkillKind; title: string; detail: string; icon: typeof UserRound }[] = [
  { id: "role", title: "Ø¯ÙˆØ± ÙˆØ¸ÙŠÙÙŠ", detail: "Ø²ÙŠ Ù…Ù‡Ù†Ø¯Ø³ Ø¨ÙŠØ§Ù†Ø§Øª Ø£Ùˆ ÙƒØ§ØªØ¨ Ù…Ø­ØªÙˆÙ‰", icon: UserRound },
  { id: "task", title: "Ù…Ù‡Ù…Ø©", detail: "Ø´ØºÙ„ Ù…ØªÙƒØ±Ø± Ø¹Ø§ÙŠØ² ØªÙ†ÙØ°Ù‡ Ø¨Ø³Ù‡ÙˆÙ„Ø©", icon: Code2 },
  { id: "workflow", title: "Ø³ÙŠØ± Ø¹Ù…Ù„", detail: "Ù…Ø¬Ù…ÙˆØ¹Ø© Ø®Ø·ÙˆØ§Øª Ù…ØªØ±Ø§Ø¨Ø·Ø©", icon: Workflow },
];

const platforms: { id: Platform; title: string; detail: string }[] = [
  { id: "claude_code", title: "Claude Code", detail: "ØªØªØ«Ø¨Øª ÙƒÙ…Ù‡Ø§Ø±Ø© Ø¯Ø§Ø®Ù„ Claude Code" },
  { id: "codex", title: "Codex", detail: "ØªØªØ«Ø¨Øª ÙƒÙ…Ù‡Ø§Ø±Ø© Ø¯Ø§Ø®Ù„ Codex" },
];

export default function NewSkillPage() {
  const router = useRouter();
  const [description, setDescription] = useState("");
  const [kind, setKind] = useState<SkillKind | null>(null);
  const [selectedPlatforms, setSelectedPlatforms] = useState<Platform[]>([]);
  const [attempted, setAttempted] = useState(false);
  const [ready, setReady] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");

  useEffect(() => {
    const request = new URLSearchParams(window.location.search).get("request");
    if (request) setDescription(request);
  }, []);

  const hasDescription = description.trim().length > 0;
  const hasPlatform = selectedPlatforms.length > 0;
  const isValid = hasDescription && kind !== null && hasPlatform;

  function togglePlatform(platform: Platform) {
    setReady(false);
    setSubmitError("");
    setSelectedPlatforms((current) =>
      current.includes(platform)
        ? current.filter((item) => item !== platform)
        : [...current, platform],
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAttempted(true);
    setReady(false);
    setSubmitError("");

    if (!isValid || submitting) return;

    setSubmitting(true);
    const selectedKind = skillKinds.find((item) => item.id === kind)?.title ?? "Ù…Ù‡Ø§Ø±Ø©";
    const cleanDescription = description.trim();
    const request = `Ù†ÙˆØ¹ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©: ${selectedKind}\n\n${cleanDescription}`;
    const projectName =
      `${selectedKind} â€” ${cleanDescription.replace(/\s+/g, " ").slice(0, 170)}`.slice(0, 255);

    try {
      const projectResult = await projectApi.create({
        name: projectName,
        description: cleanDescription,
      });
      if (projectResult.error || !projectResult.response.ok || !projectResult.data?.id) {
        throw new Error(
          projectResult.response.status === 401
            ? "Ø§Ù†ØªÙ‡Øª Ø¬Ù„Ø³Ø© ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„. Ø³Ø¬Ù‘Ù„ Ø§Ù„Ø¯Ø®ÙˆÙ„ ÙˆØ­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰."
            : "Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ù†Ø´Ø¦ Ø§Ù„Ù…Ø´Ø±ÙˆØ¹. Ø±Ø§Ø¬Ø¹ Ø§ØªØµØ§Ù„Ùƒ ÙˆØ­Ø§ÙˆÙ„ ØªØ§Ù†ÙŠ.",
        );
      }

      const designRunResult = await designRunApi.create({
        project_id: projectResult.data.id,
        request,
        targets: selectedPlatforms.map((platform) =>
          platform === "claude_code" ? "claude" : platform,
        ),
      });
      if (designRunResult.error || !designRunResult.response.ok || !designRunResult.data?.id) {
        throw new Error(
          designRunResult.response.status === 401
            ? "Ø§Ù†ØªÙ‡Øª Ø¬Ù„Ø³Ø© ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„. Ø³Ø¬Ù‘Ù„ Ø§Ù„Ø¯Ø®ÙˆÙ„ ÙˆØ­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰."
            : "Ø§Ù„Ù…Ø´Ø±ÙˆØ¹ Ø§ØªØ¹Ù…Ù„ØŒ Ù„ÙƒÙ† Ù…Ø§Ù‚Ø¯Ø±Ù†Ø§Ø´ Ù†Ø¨Ø¯Ø£ Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©. Ø­Ø§ÙˆÙ„ ØªØ§Ù†ÙŠ.",
        );
      }

      try {
        window.sessionStorage.setItem(
          designTargetsKey(designRunResult.data.id),
          JSON.stringify(selectedPlatforms),
        );
      } catch {
        setSubmitError(
          "Ø§Ù„Ø·Ù„Ø¨ Ø¨Ø¯Ø£ØŒ Ù„ÙƒÙ† Ø§Ù„Ù…ØªØµÙØ­ Ù…Ø´ Ù‚Ø§Ø¯Ø± ÙŠØ­ÙØ¸ Ø§Ù„Ù…Ù†ØµØ§Øª Ø§Ù„Ù…Ø®ØªØ§Ø±Ø©. Ø§ÙØªØ­ Ø§Ù„ØªÙ‚Ø¯Ù… Ù„Ù„Ù…ØªØ§Ø¨Ø¹Ø©.",
        );
      }
      router.push(`/skills/jobs/${encodeURIComponent(designRunResult.data.id)}`);
    } catch (error) {
      setSubmitError(
        error instanceof Error ? error.message : "Ø­ØµÙ„Øª Ù…Ø´ÙƒÙ„Ø© ÙˆØ¥Ø­Ù†Ø§ Ø¨Ù†Ø¨Ø¯Ø£ Ø§Ù„Ø·Ù„Ø¨. Ø­Ø§ÙˆÙ„ ØªØ§Ù†ÙŠ.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="skill-create-page" dir="rtl">
      <header className="skill-create-topbar">
        <Link className="skill-create-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="skill-create-brand-mark">
            <Sparkles size={18} strokeWidth={1.8} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="skill-create-back" href="/">
          <ArrowRight size={17} />
          <span>Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ø±Ø¦ÙŠØ³ÙŠØ©</span>
        </Link>
      </header>

      <div className="skill-create-main">
        <div className="skill-create-step">
          <span className="skill-create-step-number">Ù¡</span>
          <span>ÙˆØµÙ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©</span>
        </div>

        <div className="skill-create-heading">
          <div className="skill-create-symbol">
            <Sparkles size={21} strokeWidth={1.7} />
          </div>
          <h1>Ø¥ÙŠÙ‡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø© Ø§Ù„Ù„ÙŠ Ù…Ø­ØªØ§Ø¬Ù‡Ø§ØŸ</h1>
          <p>Ø§Ø¨Ø¯Ø£ Ø¨ÙˆØµÙ Ø§Ù„Ù†ØªÙŠØ¬Ø© Ø§Ù„Ù„ÙŠ Ø¹Ø§ÙŠØ² Ø§Ù„ÙˆÙƒÙŠÙ„ ÙŠØ³Ø§Ø¹Ø¯Ùƒ ØªÙˆØµÙ„ Ù„Ù‡Ø§.</p>
        </div>

        <form className="skill-create-form" onSubmit={handleSubmit} noValidate>
          <section className="skill-create-section">
            <label className="skill-create-label" htmlFor="skill-description">
              Ø§Ø­ÙƒÙŠ Ù„Ù†Ø§ Ø¹Ù† Ø§Ù„Ø¯ÙˆØ± Ø£Ùˆ Ø§Ù„Ù…Ù‡Ù…Ø©
              <span className="skill-create-required">Ù…Ø·Ù„ÙˆØ¨</span>
            </label>
            <textarea
              id="skill-description"
              className="skill-create-textarea"
              value={description}
              onChange={(event) => {
                setDescription(event.target.value);
                setReady(false);
                setSubmitError("");
              }}
              maxLength={3900}
              placeholder="Ù…Ø«Ø§Ù„: Ø¹Ø§ÙŠØ² Ù…Ø³Ø§Ø¹Ø¯ ÙŠØ±Ø§Ø¬Ø¹ ÙƒÙˆØ¯ ReactØŒ ÙŠÙƒØªØ´Ù Ø§Ù„Ù…Ø´Ø§ÙƒÙ„ØŒ ÙˆÙŠØ´Ø±Ø­Ù„ÙŠ Ø§Ù‚ØªØ±Ø§Ø­Ø§Øª Ø§Ù„Ø¥ØµÙ„Ø§Ø­ Ø®Ø·ÙˆØ© Ø¨Ø®Ø·ÙˆØ©."
              rows={5}
              aria-invalid={attempted && !hasDescription}
              aria-describedby="skill-description-hint"
            />
            <div className="skill-create-field-footer">
              <span id="skill-description-hint">Ø§ÙƒØªØ¨ Ø¨Ø·Ø±ÙŠÙ‚ØªÙƒØŒ ÙˆÙ…Ø´ Ù„Ø§Ø²Ù… ØªØ³ØªØ®Ø¯Ù… Ù…ØµØ·Ù„Ø­Ø§Øª ØªÙ‚Ù†ÙŠØ©.</span>
              <span aria-live="polite">{description.length} Ø­Ø±Ù</span>
            </div>
            {attempted && !hasDescription && (
              <p className="skill-create-field-error" role="alert">
                Ø§ÙƒØªØ¨ ÙˆØµÙÙ‹Ø§ Ø¨Ø³ÙŠØ·Ù‹Ø§ Ù„Ù„Ù…Ù‡Ø§Ø±Ø© Ø¹Ø´Ø§Ù† Ù†ÙƒÙ…Ù„.
              </p>
            )}
          </section>

          <fieldset className="skill-create-section skill-create-fieldset">
            <legend className="skill-create-label">Ù†ÙˆØ¹ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©</legend>
            <div className="skill-kind-grid">
              {skillKinds.map(({ id, title, detail, icon: Icon }) => (
                <button
                  className={`skill-choice ${kind === id ? "skill-choice-selected" : ""}`}
                  key={id}
                  type="button"
                  aria-pressed={kind === id}
                  onClick={() => {
                    setKind(id);
                    setReady(false);
                    setSubmitError("");
                  }}
                >
                  <span className="skill-choice-icon">
                    <Icon size={19} strokeWidth={1.8} />
                  </span>
                  <span className="skill-choice-copy">
                    <strong>{title}</strong>
                    <small>{detail}</small>
                  </span>
                  <span className="skill-choice-check" aria-hidden="true">
                    {kind === id && <Check size={14} />}
                  </span>
                </button>
              ))}
            </div>
            {attempted && !kind && (
              <p className="skill-create-field-error" role="alert">
                Ø§Ø®ØªØ§Ø± Ø§Ù„Ù†ÙˆØ¹ Ø§Ù„Ø£Ù‚Ø±Ø¨ Ù„ÙÙƒØ±ØªÙƒ.
              </p>
            )}
          </fieldset>

          <fieldset className="skill-create-section skill-create-fieldset">
            <legend className="skill-create-label">Ù‡ØªØ³ØªØ®Ø¯Ù… Ø§Ù„Ù…Ù‡Ø§Ø±Ø© ÙÙŠÙ†ØŸ</legend>
            <p className="skill-create-section-hint">ØªÙ‚Ø¯Ø± ØªØ®ØªØ§Ø± Ù…Ù†ØµØ© ÙˆØ§Ø­Ø¯Ø© Ø£Ùˆ Ø§Ù„Ø§ØªÙ†ÙŠÙ†.</p>
            <div className="platform-choice-grid">
              {platforms.map(({ id, title, detail }) => {
                const selected = selectedPlatforms.includes(id);
                return (
                  <button
                    className={`platform-choice ${selected ? "platform-choice-selected" : ""}`}
                    key={id}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => togglePlatform(id)}
                  >
                    <span className="platform-choice-logo" aria-hidden="true">
                      {id === "claude_code" ? <Sparkles size={19} /> : <Boxes size={19} />}
                    </span>
                    <span className="platform-choice-copy">
                      <strong>{title}</strong>
                      <small>{detail}</small>
                    </span>
                    <span className="platform-choice-check" aria-hidden="true">
                      {selected && <Check size={14} />}
                    </span>
                  </button>
                );
              })}
            </div>
            {attempted && !hasPlatform && (
              <p className="skill-create-field-error" role="alert">
                Ø§Ø®ØªØ§Ø± Ù…Ù†ØµØ© ÙˆØ§Ø­Ø¯Ø© Ø¹Ù„Ù‰ Ø§Ù„Ø£Ù‚Ù„.
              </p>
            )}
          </fieldset>

          <div className="skill-create-submit-row">
            <p className="skill-create-privacy">
              <BookOpenCheck size={16} />
              Ù‡ØªØ±Ø§Ø¬Ø¹ Ø§Ù„Ù…Ù‡Ø§Ø±Ø© Ù‚Ø¨Ù„ Ù…Ø§ ØªØ³ØªØ®Ø¯Ù…Ù‡Ø§.
            </p>
            <button className="skill-create-submit" type="submit" disabled={submitting}>
              <span>Ù…ØªØ§Ø¨Ø¹Ø©</span>
              <ArrowRight size={17} />
            </button>
          </div>
          {submitError && (
            <p className="skill-create-field-error" role="alert">
              {submitError}
            </p>
          )}
          {ready && (
            <p className="skill-create-api-note" role="status">
              Ø§Ù„Ø¨ÙŠØ§Ù†Ø§Øª Ù…ÙƒØªÙ…Ù„Ø©. Ù‡ÙŠØªÙˆØµÙ„ Ø§Ù„Ø¥Ø±Ø³Ø§Ù„ Ø¨Ø§Ù„Ø®Ø¯Ù…Ø© Ù„Ù…Ø§ ÙŠØ¬Ù‡Ø² Ù…Ø³Ø§Ø± Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©.
            </p>
          )}
        </form>
      </div>
    </main>
  );
}
