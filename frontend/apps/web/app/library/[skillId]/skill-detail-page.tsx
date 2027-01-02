"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { ArrowLeft, BookOpen, ExternalLink, FileText, History, Sparkles, Star } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import LanguageToggle from "@/components/language-toggle";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine, type ApiErrorInfo } from "@/lib/api/errors";
import {
  downloadRegistryPackage,
  registryApi,
  type RegistryRatingSummary,
  type RegistrySkill,
  type RegistrySkillVersion,
} from "@/lib/api/registry";
import { packagePlatforms, platformLabel, type RegistryPackagePlatform } from "@/lib/platforms";
import { safeHttpUrl } from "@/lib/safe-url";
import { useI18n } from "@/lib/i18n/client";
import { intlLocale } from "@/lib/i18n/config";

const registry = registryApi(createApiClient());

type Tab = "overview" | "versions" | "sources" | "files" | "ratings";
const tabs: Array<{ id: Tab; icon: typeof BookOpen }> = [
  { id: "overview", icon: BookOpen },
  { id: "versions", icon: History },
  { id: "sources", icon: ExternalLink },
  { id: "files", icon: FileText },
  { id: "ratings", icon: Star },
];

/** A failed Registry call, classified. */
class FailedLoad extends Error {
  constructor(readonly info: ApiErrorInfo) {
    super("skill load failed");
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonEmpty(value: unknown): string | null {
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
  const { locale, dir, t, plural } = useI18n();
  const dateFormat = useMemo(
    () => new Intl.DateTimeFormat(intlLocale[locale], { dateStyle: "medium" }),
    [locale],
  );
  const [skill, setSkill] = useState<RegistrySkill | null>(null);
  const [versions, setVersions] = useState<RegistrySkillVersion[]>([]);
  const [rating, setRating] = useState<RegistryRatingSummary | null>(null);
  const [ratingFailed, setRatingFailed] = useState(false);
  const [activeTab, setActiveTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  // Failures are kept as what failed, not as text, so their message follows a language switch.
  const [error, setError] = useState<ApiErrorInfo | null>(null);
  const [chosenPlatform, setChosenPlatform] = useState<RegistryPackagePlatform | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<{
    info: ApiErrorInfo;
    platform: RegistryPackagePlatform;
  } | null>(null);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    function signOut() {
      clearAccessToken();
      router.replace("/auth/sign-in");
    }

    async function loadDetail() {
      try {
        const [skillResult, versionsResult] = await Promise.all([
          registry.get(skillId, controller.signal),
          registry.listVersions(skillId, controller.signal),
        ]);
        if (!skillResult.response.ok || skillResult.error || !skillResult.data) {
          if (skillResult.response.status === 401) return signOut();
          throw new FailedLoad(classifyApiError(skillResult.response, skillResult.error));
        }
        if (!versionsResult.response.ok || versionsResult.error || !versionsResult.data) {
          if (versionsResult.response.status === 401) return signOut();
          throw new FailedLoad(classifyApiError(versionsResult.response, versionsResult.error));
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
          // The rating is extra: the page works without it, and says so.
          try {
            const ratingResult = await registry.ratingSummary(
              skillId,
              latestVersion.id,
              controller.signal,
            );
            if (!active) return;
            if (ratingResult.response.ok && ratingResult.data) setRating(ratingResult.data);
            else setRatingFailed(true);
          } catch (caught) {
            if (active && !(caught instanceof DOMException && caught.name === "AbortError"))
              setRatingFailed(true);
          }
        }
      } catch (caught) {
        if (!active || (caught instanceof DOMException && caught.name === "AbortError")) return;
        setError(caught instanceof FailedLoad ? caught.info : classifyThrown(caught));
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
  const title = nonEmpty(spec.meta.title) ?? nonEmpty(skill?.name) ?? t("skillDetail.untitled");
  const summary = nonEmpty(spec.meta.summary) ?? nonEmpty(skill?.description);
  const domain = nonEmpty(spec.meta.domain);
  const kind = nonEmpty(spec.meta.kind) ?? "—";
  const platforms = spec.targets.map(platformLabel);
  const downloadPlatforms = packagePlatforms(spec.targets);
  const platform =
    chosenPlatform && downloadPlatforms.includes(chosenPlatform)
      ? chosenPlatform
      : (downloadPlatforms[0] ?? null);

  async function handleDownload() {
    if (!currentVersion || !platform || downloading) return;
    setDownloading(true);
    setDownloadError(null);
    try {
      await downloadRegistryPackage(skillId, currentVersion.version_number, platform);
    } catch (caught) {
      const info = classifyThrown(caught, "download_skill");
      if (info.kind === "unauthorized") clearAccessToken();
      setDownloadError({ info, platform });
    } finally {
      setDownloading(false);
    }
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    // The arrow keys follow the reading direction of the page's language.
    const isRtl = dir === "rtl";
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
      <main className="skill-detail-page" aria-busy="true">
        <p className="skill-detail-loading" role="status">
          {t("skillDetail.loading")}
        </p>
      </main>
    );
  }
  if (error || !skill) {
    return (
      <main className="skill-detail-page">
        <div className="skill-detail-empty" role="alert">
          <h1>
            {error?.kind === "not_found"
              ? t("skillDetail.notFoundTitle")
              : t("skillDetail.failedTitle")}
          </h1>
          {error && <p>{errorLine(error, "load_skill", { locale })}</p>}
          <Link href="/library">{t("skillDetail.back")}</Link>
        </div>
      </main>
    );
  }

  const summaryNode = summary ? (
    <AutoDir as="p">{summary}</AutoDir>
  ) : (
    <p>{t("skillDetail.noDescription")}</p>
  );

  return (
    <main className="skill-detail-page">
      <header className="skill-detail-topbar">
        <div className="topbar-actions">
          <Link className="skill-detail-back" href="/library">
            <ArrowLeft size={17} className="flip-rtl" /> {t("skillDetail.back")}
          </Link>
          <LanguageToggle />
        </div>
        <Link className="skill-detail-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="skill-detail-brand-mark">
            <Sparkles size={17} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
      </header>

      <section className="skill-detail-content" aria-labelledby="skill-detail-title">
        <div className="skill-detail-hero">
          <div className="skill-detail-copy">
            <div className="skill-detail-badges">
              {domain ? (
                <AutoDir className="skill-detail-category">{domain}</AutoDir>
              ) : (
                <span className="skill-detail-category">{t("skillDetail.noDomain")}</span>
              )}
              <span className="skill-detail-version">
                {currentVersion
                  ? t("skillDetail.currentVersion", { number: currentVersion.version_number })
                  : t("skillDetail.noVersions")}
              </span>
            </div>
            <AutoDir as="h1" id="skill-detail-title">
              {title}
            </AutoDir>
            {summaryNode}
            <div className="skill-detail-platforms" aria-label={t("skillDetail.platforms")}>
              {platforms.length ? (
                platforms.map((platform) => <span key={platform}>{platform}</span>)
              ) : (
                <span>{t("skillDetail.noPlatforms")}</span>
              )}
            </div>
            <div className="skill-detail-meta">
              <span>
                <BookOpen size={15} /> {plural("skillDetail.sourceCount", spec.sources.length)}
              </span>
              <span>
                {t("skillDetail.kind")} <AutoDir>{kind}</AutoDir>
              </span>
              <span>
                {t("skillDetail.published")} {dateFormat.format(new Date(skill.created_at))}
              </span>
            </div>
          </div>
          <div className="skill-detail-actions">
            <button type="button" disabled title={t("skillDetail.comingSoon")}>
              {t("skillDetail.use")}
            </button>
            {downloadPlatforms.length > 1 && (
              <label className="skill-detail-platform-picker">
                <span>{t("skillDetail.downloadPlatform")}</span>
                <select
                  value={platform ?? ""}
                  onChange={(event) =>
                    setChosenPlatform(event.target.value as RegistryPackagePlatform)
                  }
                >
                  {downloadPlatforms.map((value) => (
                    <option key={value} value={value}>
                      {platformLabel(value)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <button
              className="skill-detail-download"
              type="button"
              disabled={!currentVersion || !platform || downloading}
              aria-busy={downloading}
              onClick={() => void handleDownload()}
            >
              {downloading
                ? t("skillDetail.downloading")
                : downloadPlatforms.length === 1 && platform
                  ? t("skillDetail.downloadFor", { platform: platformLabel(platform) })
                  : t("skillDetail.download")}
            </button>
            {downloadError ? (
              <p className="skill-detail-download-error" role="alert">
                {errorLine(downloadError.info, "download_skill", {
                  locale,
                  target: platformLabel(downloadError.platform),
                })}{" "}
                {downloadError.info.kind === "unauthorized" && (
                  <Link href="/auth/sign-in">{t("skillDetail.signIn")}</Link>
                )}
              </p>
            ) : (
              <span>
                {currentVersion && !platform
                  ? t("skillDetail.noDownloadPlatforms")
                  : t("skillDetail.actionsNote")}
              </span>
            )}
          </div>
        </div>

        <nav
          className="skill-detail-tabs"
          aria-label={t("skillDetail.tabsLabel")}
          aria-orientation="horizontal"
          role="tablist"
        >
          {tabs.map(({ id, icon: Icon }, index) => (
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
              <Icon size={16} /> {t(`skillDetail.tabs.${id}`)}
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
                <span className="skill-detail-eyebrow">{t("skillDetail.about")}</span>
                <AutoDir as="h2">{title}</AutoDir>
                {summaryNode}
              </div>
              <div className="skill-detail-facts">
                <div>
                  <span>{t("skillDetail.facts.domain")}</span>
                  <strong>
                    {domain ? <AutoDir>{domain}</AutoDir> : t("skillDetail.noDomain")}
                  </strong>
                </div>
                <div>
                  <span>{t("skillDetail.facts.version")}</span>
                  <strong>{currentVersion ? `v${currentVersion.version_number}` : "—"}</strong>
                </div>
                <div>
                  <span>{t("skillDetail.facts.platforms")}</span>
                  <strong>{platforms.join(t("skillDetail.listSeparator")) || "—"}</strong>
                </div>
                <div>
                  <span>{t("skillDetail.facts.sources")}</span>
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
                    <strong>
                      {t("skillDetail.versionLabel", { number: version.version_number })}
                    </strong>
                    <span>{dateFormat.format(new Date(version.created_at))}</span>
                    <code dir="ltr">{version.id}</code>
                  </li>
                ))}
              </ol>
            ) : (
              <EmptyDetail
                icon={History}
                title={t("skillDetail.noVersions")}
                description={t("skillDetail.noVersionsHint")}
              />
            ))}
          {activeTab === "sources" &&
            (spec.sources.length ? (
              <ul className="skill-detail-source-list">
                {spec.sources.map((source, index) => {
                  const url = safeHttpUrl(source.url);
                  const label =
                    nonEmpty(source.title) ?? nonEmpty(source.url) ?? t("skillDetail.source");
                  const licence = nonEmpty(source.licence);
                  return (
                    <li key={nonEmpty(source.id) ?? String(index)}>
                      {url ? (
                        <a href={url} target="_blank" rel="noreferrer">
                          <AutoDir>{label}</AutoDir>
                          <ExternalLink size={14} />
                        </a>
                      ) : (
                        <AutoDir>{label}</AutoDir>
                      )}
                      {licence && (
                        <small>
                          {t("skillDetail.licence")} <AutoDir>{licence}</AutoDir>
                        </small>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <EmptyDetail
                icon={ExternalLink}
                title={t("skillDetail.noSources")}
                description={t("skillDetail.noSourcesHint")}
              />
            ))}
          {activeTab === "files" && (
            <EmptyDetail
              icon={FileText}
              title={t("skillDetail.filesTitle")}
              description={t("skillDetail.filesHint")}
            />
          )}
          {activeTab === "ratings" &&
            (ratingFailed ? (
              <div className="skill-detail-rating" role="status">
                <Star size={20} />
                <span>{t("skillDetail.ratingsUnavailable")}</span>
              </div>
            ) : (
              <div className="skill-detail-rating" role="status">
                <Star size={20} />
                <strong>
                  {rating?.average_score == null
                    ? t("skillDetail.noAverage")
                    : t("skillDetail.average", { score: rating.average_score.toFixed(1) })}
                </strong>
                <span>{plural("skillDetail.ratingCount", rating?.rating_count ?? 0)}</span>
              </div>
            ))}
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
