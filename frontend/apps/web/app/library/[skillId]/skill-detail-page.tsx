"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import {
  ArrowRight,
  BookOpen,
  ExternalLink,
  FileText,
  History,
  MessageSquare,
  Sparkles,
  Star,
} from "lucide-react";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import {
  registryApi,
  type RegistryRatingSummary,
  type RegistrySkill,
  type RegistrySkillVersion,
} from "@/lib/api/registry";

const registry = registryApi(createApiClient());

type Tab = "overview" | "versions" | "sources" | "files" | "ratings";
const tabs: Array<{ id: Tab; label: string; icon: typeof BookOpen }> = [
  { id: "overview", label: "Ù†Ø¸Ø±Ø© Ø¹Ø§Ù…Ø©", icon: BookOpen },
  { id: "versions", label: "Ø§Ù„Ø¥ØµØ¯Ø§Ø±Ø§Øª", icon: History },
  { id: "sources", label: "Ø§Ù„Ù…ØµØ§Ø¯Ø±", icon: ExternalLink },
  { id: "files", label: "Ø§Ù„Ù…Ù„ÙØ§Øª", icon: FileText },
  { id: "ratings", label: "Ø§Ù„ØªÙ‚ÙŠÙŠÙ…Ø§Øª", icon: Star },
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function readSkillSpec(version: RegistrySkillVersion | null) {
  const data = version?.spec_data;
  const spec = isRecord(data) ? data : {};
  const meta = isRecord(spec.skill) ? spec.skill : {};
  const sources = Array.isArray(spec.sources) ? spec.sources.filter(isRecord) : [];
  const targets = Array.isArray(spec.targets)
    ? spec.targets.filter((target): target is string => typeof target === "string")
    : [];
  return { meta, sources, targets };
}

export default function SkillDetailPage({ skillId }: { skillId: string }) {
  const router = useRouter();
  const [skill, setSkill] = useState<RegistrySkill | null>(null);
  const [versions, setVersions] = useState<RegistrySkillVersion[]>([]);
  const [rating, setRating] = useState<RegistryRatingSummary | null>(null);
  const [activeTab, setActiveTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    async function loadDetail() {
      try {
        const [skillResult, versionsResult] = await Promise.all([
          registry.get(skillId, controller.signal),
          registry.listVersions(skillId, controller.signal),
        ]);
        if (!skillResult.response.ok || skillResult.error || !skillResult.data) {
          if (skillResult.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new Error("ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ ØªÙØ§ØµÙŠÙ„ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©.");
        }
        if (!versionsResult.response.ok || versionsResult.error || !versionsResult.data) {
          if (versionsResult.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new Error("ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ø¥ØµØ¯Ø§Ø±Ø§Øª Ø§Ù„Ù…Ù‡Ø§Ø±Ø©.");
        }

        const orderedVersions = [...versionsResult.data].sort(
          (left, right) => right.version_number - left.version_number,
        );
        if (active) {
          setSkill(skillResult.data);
          setVersions(orderedVersions);
        }
        const latestVersion = orderedVersions[0];
        if (latestVersion) {
          const ratingResult = await registry.ratingSummary(
            skillId,
            latestVersion.id,
            controller.signal,
          );
          if (active && ratingResult.response.ok && ratingResult.data) {
            setRating(ratingResult.data);
          }
        }
      } catch (loadError) {
        if (!active || (loadError instanceof DOMException && loadError.name === "AbortError"))
          return;
        setError(loadError instanceof Error ? loadError.message : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ ØªÙØ§ØµÙŠÙ„ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©.");
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadDetail();
    return () => {
      active = false;
      controller.abort();
    };
  }, [router, skillId]);

  const currentVersion = versions[0] ?? null;
  const spec = useMemo(() => readSkillSpec(currentVersion), [currentVersion]);
  const title = text(spec.meta.title) ?? skill?.name ?? "Ø§Ù„Ù…Ù‡Ø§Ø±Ø©";
  const summary = text(spec.meta.summary) ?? skill?.description ?? "Ù„Ø§ ÙŠÙˆØ¬Ø¯ ÙˆØµÙ Ù„Ù‡Ø°Ù‡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©.";
  const domain = text(spec.meta.domain) ?? "ØºÙŠØ± Ù…ØµÙ†Ù‘Ù";
  const kind = text(spec.meta.kind) ?? "â€”";

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const isRtl = event.currentTarget.closest("[dir]")?.getAttribute("dir") === "rtl";
    let nextIndex = index;
    if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = tabs.length - 1;
    else if (event.key === "ArrowRight")
      nextIndex = (index + (isRtl ? -1 : 1) + tabs.length) % tabs.length;
    else if (event.key === "ArrowLeft")
      nextIndex = (index + (isRtl ? 1 : -1) + tabs.length) % tabs.length;
    else return;
    event.preventDefault();
    setActiveTab(tabs[nextIndex].id);
    tabRefs.current[nextIndex]?.focus();
  }

  if (loading) {
    return (
      <main className="skill-detail-page" dir="rtl">
        <p className="skill-detail-loading" role="status">
          Ø¬Ø§Ø±Ù ØªØ­Ù…ÙŠÙ„ ØªÙØ§ØµÙŠÙ„ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©â€¦
        </p>
      </main>
    );
  }
  if (error || !skill) {
    return (
      <main className="skill-detail-page" dir="rtl">
        <div className="skill-detail-empty" role="alert">
          <h1>ØªØ¹Ø°Ø± Ø¹Ø±Ø¶ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©</h1>
          <p>{error || "Ø§Ù„Ù…Ù‡Ø§Ø±Ø© ØºÙŠØ± Ù…ÙˆØ¬ÙˆØ¯Ø©."}</p>
          <Link href="/library">Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ù…ÙƒØªØ¨Ø©</Link>
        </div>
      </main>
    );
  }

  return (
    <main className="skill-detail-page" dir="rtl">
      <header className="skill-detail-topbar">
        <Link className="skill-detail-back" href="/library">
          <ArrowRight size={17} /> Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ù…ÙƒØªØ¨Ø©
        </Link>
        <Link className="skill-detail-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="skill-detail-brand-mark">
            <Sparkles size={17} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
      </header>

      <section className="skill-detail-content" aria-labelledby="skill-detail-title">
        <div className="skill-detail-hero">
          <div className="skill-detail-copy">
            <div className="skill-detail-badges">
              <span className="skill-detail-category">{domain}</span>
              <span className="skill-detail-version">
                {currentVersion
                  ? `Ø§Ù„Ø¥ØµØ¯Ø§Ø± Ø§Ù„Ø­Ø§Ù„ÙŠ Â· v${currentVersion.version_number}`
                  : "Ù„Ø§ ØªÙˆØ¬Ø¯ Ø¥ØµØ¯Ø§Ø±Ø§Øª"}
              </span>
            </div>
            <h1 id="skill-detail-title">{title}</h1>
            <p>{summary}</p>
            <div className="skill-detail-platforms" aria-label="Ø§Ù„Ù…Ù†ØµØ§Øª Ø§Ù„Ù…ØªØ§Ø­Ø©">
              {spec.targets.length ? (
                spec.targets.map((target) => <span key={target}>{target}</span>)
              ) : (
                <span>Ø§Ù„Ù…Ù†ØµØ§Øª ØºÙŠØ± Ù…Ø­Ø¯Ø¯Ø©</span>
              )}
            </div>
            <div className="skill-detail-meta">
              <span>
                <BookOpen size={15} /> {spec.sources.length} Ù…ØµØ§Ø¯Ø±
              </span>
              <span>Ø§Ù„Ù†ÙˆØ¹: {kind}</span>
              <span>
                ØªØ§Ø±ÙŠØ® Ø§Ù„Ù†Ø´Ø±:{" "}
                {new Intl.DateTimeFormat("ar-EG", { dateStyle: "medium" }).format(
                  new Date(skill.created_at),
                )}
              </span>
            </div>
          </div>
          <div className="skill-detail-actions">
            <button
              type="button"
              disabled
              title="Ø§Ø³ØªØ®Ø¯Ø§Ù… Ù…Ù‡Ø§Ø±Ø© Ù…Ù†Ø´ÙˆØ±Ø© ØºÙŠØ± Ù…ØªØ§Ø­ ÙÙŠ Ø¹Ù‚Ø¯ Ø§Ù„Ù€Backend Ø§Ù„Ø­Ø§Ù„ÙŠ"
            >
              Ø§Ø³ØªØ®Ø¯Ù… Ø§Ù„Ù…Ù‡Ø§Ø±Ø©
            </button>
            <button
              className="skill-detail-download"
              type="button"
              disabled
              title="Ø§Ù„ØªÙ†Ø²ÙŠÙ„ Ù…ØªØ§Ø­ Ù„Ø­Ø²Ù… ØªÙ… Ø¥Ù†Ø´Ø§Ø¤Ù‡Ø§ Ù…Ù† Ø®Ù„Ø§Ù„ compilation run"
            >
              ØªÙ†Ø²ÙŠÙ„ Ø§Ù„Ø­Ø²Ù…Ø©
            </button>
            <span>ØªÙ‚Ø¯Ø± ØªØ³ØªØ¹Ø±Ø¶ Ø¨ÙŠØ§Ù†Ø§Øª Ø§Ù„Ù†Ø´Ø± ÙˆØ§Ù„Ø¥ØµØ¯Ø§Ø±Ø§Øª ÙˆØ§Ù„Ù…ØµØ§Ø¯Ø± ÙˆØ§Ù„ØªÙ‚ÙŠÙŠÙ…Ø§Øª.</span>
          </div>
        </div>

        <nav
          className="skill-detail-tabs"
          aria-label="ØªÙØ§ØµÙŠÙ„ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©"
          aria-orientation="horizontal"
          role="tablist"
        >
          {tabs.map(({ id, label, icon: Icon }, index) => (
            <button
              key={id}
              ref={(element) => {
                tabRefs.current[index] = element;
              }}
              id={`skill-tab-${id}`}
              type="button"
              role="tab"
              aria-selected={activeTab === id}
              aria-controls="skill-detail-panel"
              tabIndex={activeTab === id ? 0 : -1}
              className={activeTab === id ? "is-active" : ""}
              onKeyDown={(event) => handleTabKeyDown(event, index)}
              onClick={() => setActiveTab(id)}
            >
              <Icon size={16} /> {label}
            </button>
          ))}
        </nav>

        <section
          className="skill-detail-panel"
          id="skill-detail-panel"
          role="tabpanel"
          aria-labelledby={`skill-tab-${activeTab}`}
          tabIndex={0}
        >
          {activeTab === "overview" && (
            <div className="skill-detail-overview">
              <div>
                <span className="skill-detail-eyebrow">Ø¹Ù† Ø§Ù„Ù…Ù‡Ø§Ø±Ø©</span>
                <h2>{title}</h2>
                <p>{summary}</p>
              </div>
              <div className="skill-detail-facts">
                <div>
                  <span>Ø§Ù„ØªØµÙ†ÙŠÙ</span>
                  <strong>{domain}</strong>
                </div>
                <div>
                  <span>Ø§Ù„Ø¥ØµØ¯Ø§Ø± Ø§Ù„Ø­Ø§Ù„ÙŠ</span>
                  <strong>{currentVersion ? `v${currentVersion.version_number}` : "â€”"}</strong>
                </div>
                <div>
                  <span>Ø§Ù„Ù…Ù†ØµØ§Øª</span>
                  <strong>{spec.targets.join("ØŒ ") || "â€”"}</strong>
                </div>
                <div>
                  <span>Ø¹Ø¯Ø¯ Ø§Ù„Ù…ØµØ§Ø¯Ø±</span>
                  <strong>{spec.sources.length}</strong>
                </div>
              </div>
            </div>
          )}
          {activeTab === "versions" &&
            (versions.length ? (
              <ol className="skill-detail-version-list">
                {versions.map((version) => (
                  <li key={version.id}>
                    <strong>Ø§Ù„Ø¥ØµØ¯Ø§Ø± v{version.version_number}</strong>
                    <span>
                      {new Intl.DateTimeFormat("ar-EG", { dateStyle: "medium" }).format(
                        new Date(version.created_at),
                      )}
                    </span>
                    <code dir="ltr">{version.id}</code>
                  </li>
                ))}
              </ol>
            ) : (
              <EmptyDetail
                icon={History}
                title="Ù„Ø§ ØªÙˆØ¬Ø¯ Ø¥ØµØ¯Ø§Ø±Ø§Øª"
                description="Ù„Ù… ØªÙÙ†Ø´Ø± Ù†Ø³Ø®Ø© Ù…Ù† Ù‡Ø°Ù‡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø© Ø¨Ø¹Ø¯."
              />
            ))}
          {activeTab === "sources" &&
            (spec.sources.length ? (
              <ul className="skill-detail-source-list">
                {spec.sources.map((source, index) => (
                  <li key={text(source.id) ?? String(index)}>
                    <a href={text(source.url) ?? "#"} target="_blank" rel="noreferrer">
                      {text(source.title) ?? text(source.url) ?? "Ù…ØµØ¯Ø±"}
                      <ExternalLink size={14} />
                    </a>
                    {text(source.licence) && <small>Ø§Ù„ØªØ±Ø®ÙŠØµ: {text(source.licence)}</small>}
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyDetail
                icon={ExternalLink}
                title="Ù„Ø§ ØªÙˆØ¬Ø¯ Ù…ØµØ§Ø¯Ø±"
                description="Ù„Ø§ ÙŠØ­ØªÙˆÙŠ Ø§Ù„Ø¥ØµØ¯Ø§Ø± Ø§Ù„Ø­Ø§Ù„ÙŠ Ø¹Ù„Ù‰ Ù…ØµØ§Ø¯Ø± Ù…Ø³Ø¬Ù„Ø©."
              />
            ))}
          {activeTab === "files" && (
            <EmptyDetail
              icon={FileText}
              title="Ù…Ù„ÙØ§Øª Ø§Ù„Ø­Ø²Ù…Ø© ØºÙŠØ± Ù…ØªØ§Ø­Ø© Ù‡Ù†Ø§"
              description="Ù…Ø¹Ø§ÙŠÙ†Ø© Ø§Ù„Ù…Ù„ÙØ§Øª ÙˆØ§Ù„ØªÙ†Ø²ÙŠÙ„ Ù…ØªØ§Ø­Ø§Ù† Ø¨Ø¹Ø¯ Ø¥Ù†Ø´Ø§Ø¡ compilation run Ù…Ù† ØµÙØ­Ø© Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©."
            />
          )}
          {activeTab === "ratings" && (
            <div className="skill-detail-rating" role="status">
              <Star size={20} />
              <strong>
                {rating?.average_score == null
                  ? "Ù„Ø§ ÙŠÙˆØ¬Ø¯ Ù…ØªÙˆØ³Ø· ØªÙ‚ÙŠÙŠÙ…"
                  : `${rating.average_score.toFixed(1)} / 5`}
              </strong>
              <span>{rating?.rating_count ?? 0} ØªÙ‚ÙŠÙŠÙ…Ø§Øª</span>
            </div>
          )}
        </section>
      </section>
    </main>
  );
}

function EmptyDetail({
  icon: Icon,
  title,
  description,
}: {
  icon: typeof BookOpen;
  title: string;
  description: string;
}) {
  return (
    <div className="skill-detail-empty" role="status">
      <span>
        <Icon size={21} />
      </span>
      <h2>{title}</h2>
      <p>{description}</p>
    </div>
  );
}
