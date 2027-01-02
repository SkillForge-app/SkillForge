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
  Sparkles,
  Star,
} from "lucide-react";
import AutoDir from "@/components/auto-dir";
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

const registry = registryApi(createApiClient());

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  back: "العودة للمكتبة",
  loading: "جارٍ تحميل تفاصيل المهارة…",
  failedTitle: "تعذر عرض المهارة",
  notFoundTitle: "المهارة دي مش موجودة",
  tabs: {
    overview: "نظرة عامة",
    versions: "الإصدارات",
    sources: "المصادر",
    files: "الملفات",
    ratings: "التقييمات",
  },
  tabsLabel: "تفاصيل المهارة",
  untitled: "المهارة",
  noDescription: "لا يوجد وصف لهذه المهارة.",
  noDomain: "غير مصنّف",
  currentVersion: (number: number) => `الإصدار الحالي · v${number}`,
  noVersions: "لا توجد إصدارات",
  platforms: "المنصات المتاحة",
  noPlatforms: "المنصات غير محددة",
  sourceCount: (count: number) => (count === 1 ? "مصدر واحد" : `${count} مصادر`),
  kind: "النوع:",
  published: "تاريخ النشر:",
  use: "استخدم المهارة",
  download: "تنزيل الحزمة",
  downloadFor: (platform: string) => `تنزيل حزمة ${platform}`,
  downloading: "جارٍ تنزيل الحزمة…",
  downloadPlatform: "منصة الحزمة",
  noDownloadPlatforms: "الإصدار ده مالوش منصة نقدر نجهّز لها حزمة.",
  signIn: "تسجيل الدخول",
  comingSoon: "متاح قريبًا",
  actionsNote: "نزّل حزمة الإصدار الحالي للمنصة اللي تختارها.",
  about: "عن المهارة",
  facts: {
    domain: "التصنيف",
    version: "الإصدار الحالي",
    platforms: "المنصات",
    sources: "عدد المصادر",
  },
  versionLabel: (number: number) => `الإصدار v${number}`,
  noVersionsHint: "لم تُنشر نسخة من هذه المهارة بعد.",
  noSources: "لا توجد مصادر",
  noSourcesHint: "لا يحتوي الإصدار الحالي على مصادر مسجلة.",
  source: "مصدر",
  licence: "الترخيص:",
  filesTitle: "ملفات الحزمة غير متاحة هنا",
  filesHint:
    "معاينة الملفات متاحة للحزم اللي بتجهّزها من صفحة إنشاء المهارة. تقدر تنزّل حزمة الإصدار الحالي من زرار التنزيل.",
  noAverage: "لا يوجد متوسط تقييم",
  average: (score: number) => `${score.toFixed(1)} / 5`,
  ratingCount: (count: number) => (count === 1 ? "تقييم واحد" : `${count} تقييمات`),
  ratingsUnavailable: "التقييمات مش متاحة دلوقتي.",
};

type Tab = keyof typeof text.tabs;
const tabs: Array<{ id: Tab; icon: typeof BookOpen }> = [
  { id: "overview", icon: BookOpen },
  { id: "versions", icon: History },
  { id: "sources", icon: ExternalLink },
  { id: "files", icon: FileText },
  { id: "ratings", icon: Star },
];

/** An error that already carries what to show. */
class ShownError extends Error {
  constructor(readonly info: ApiErrorInfo) {
    super(errorLine(info, "load_skill"));
  }
}

const dateFormat = new Intl.DateTimeFormat("ar-EG", { dateStyle: "medium" });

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
  const [skill, setSkill] = useState<RegistrySkill | null>(null);
  const [versions, setVersions] = useState<RegistrySkillVersion[]>([]);
  const [rating, setRating] = useState<RegistryRatingSummary | null>(null);
  const [ratingFailed, setRatingFailed] = useState(false);
  const [activeTab, setActiveTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; notFound: boolean } | null>(null);
  const [chosenPlatform, setChosenPlatform] = useState<RegistryPackagePlatform | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<{
    message: string;
    signIn: boolean;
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
          throw new ShownError(classifyApiError(skillResult.response, skillResult.error));
        }
        if (!versionsResult.response.ok || versionsResult.error || !versionsResult.data) {
          if (versionsResult.response.status === 401) return signOut();
          throw new ShownError(classifyApiError(versionsResult.response, versionsResult.error));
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
        const info = caught instanceof ShownError ? caught.info : classifyThrown(caught);
        setError({ message: errorLine(info, "load_skill"), notFound: info.kind === "not_found" });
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
  const title = nonEmpty(spec.meta.title) ?? nonEmpty(skill?.name) ?? text.untitled;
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
      setDownloadError({
        message: errorLine(info, "download_skill", { target: platformLabel(platform) }),
        signIn: info.kind === "unauthorized",
      });
    } finally {
      setDownloading(false);
    }
  }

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
      <main className="skill-detail-page" dir="rtl" aria-busy="true">
        <p className="skill-detail-loading" role="status">
          {text.loading}
        </p>
      </main>
    );
  }
  if (error || !skill) {
    return (
      <main className="skill-detail-page" dir="rtl">
        <div className="skill-detail-empty" role="alert">
          <h1>{error?.notFound ? text.notFoundTitle : text.failedTitle}</h1>
          {error && <p>{error.message}</p>}
          <Link href="/library">{text.back}</Link>
        </div>
      </main>
    );
  }

  const summaryNode = summary ? <AutoDir as="p">{summary}</AutoDir> : <p>{text.noDescription}</p>;

  return (
    <main className="skill-detail-page" dir="rtl">
      <header className="skill-detail-topbar">
        <Link className="skill-detail-back" href="/library">
          <ArrowRight size={17} /> {text.back}
        </Link>
        <Link className="skill-detail-brand" href="/" aria-label={text.home}>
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
              {domain ? (
                <AutoDir className="skill-detail-category">{domain}</AutoDir>
              ) : (
                <span className="skill-detail-category">{text.noDomain}</span>
              )}
              <span className="skill-detail-version">
                {currentVersion
                  ? text.currentVersion(currentVersion.version_number)
                  : text.noVersions}
              </span>
            </div>
            <AutoDir as="h1" id="skill-detail-title">
              {title}
            </AutoDir>
            {summaryNode}
            <div className="skill-detail-platforms" aria-label={text.platforms}>
              {platforms.length ? (
                platforms.map((platform) => <span key={platform}>{platform}</span>)
              ) : (
                <span>{text.noPlatforms}</span>
              )}
            </div>
            <div className="skill-detail-meta">
              <span>
                <BookOpen size={15} /> {text.sourceCount(spec.sources.length)}
              </span>
              <span>
                {text.kind} <AutoDir>{kind}</AutoDir>
              </span>
              <span>
                {text.published} {dateFormat.format(new Date(skill.created_at))}
              </span>
            </div>
          </div>
          <div className="skill-detail-actions">
            <button type="button" disabled title={text.comingSoon}>
              {text.use}
            </button>
            {downloadPlatforms.length > 1 && (
              <label className="skill-detail-platform-picker">
                <span>{text.downloadPlatform}</span>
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
                ? text.downloading
                : downloadPlatforms.length === 1 && platform
                  ? text.downloadFor(platformLabel(platform))
                  : text.download}
            </button>
            {downloadError ? (
              <p className="skill-detail-download-error" role="alert">
                {downloadError.message}{" "}
                {downloadError.signIn && <Link href="/auth/sign-in">{text.signIn}</Link>}
              </p>
            ) : (
              <span>
                {currentVersion && !platform ? text.noDownloadPlatforms : text.actionsNote}
              </span>
            )}
          </div>
        </div>

        <nav
          className="skill-detail-tabs"
          aria-label={text.tabsLabel}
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
              <Icon size={16} /> {text.tabs[id]}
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
                <span className="skill-detail-eyebrow">{text.about}</span>
                <AutoDir as="h2">{title}</AutoDir>
                {summaryNode}
              </div>
              <div className="skill-detail-facts">
                <div>
                  <span>{text.facts.domain}</span>
                  <strong>{domain ? <AutoDir>{domain}</AutoDir> : text.noDomain}</strong>
                </div>
                <div>
                  <span>{text.facts.version}</span>
                  <strong>{currentVersion ? `v${currentVersion.version_number}` : "—"}</strong>
                </div>
                <div>
                  <span>{text.facts.platforms}</span>
                  <strong>{platforms.join("، ") || "—"}</strong>
                </div>
                <div>
                  <span>{text.facts.sources}</span>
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
                    <strong>{text.versionLabel(version.version_number)}</strong>
                    <span>{dateFormat.format(new Date(version.created_at))}</span>
                    <code dir="ltr">{version.id}</code>
                  </li>
                ))}
              </ol>
            ) : (
              <EmptyDetail
                icon={History}
                title={text.noVersions}
                description={text.noVersionsHint}
              />
            ))}
          {activeTab === "sources" &&
            (spec.sources.length ? (
              <ul className="skill-detail-source-list">
                {spec.sources.map((source, index) => {
                  const url = safeHttpUrl(source.url);
                  const label = nonEmpty(source.title) ?? nonEmpty(source.url) ?? text.source;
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
                          {text.licence} <AutoDir>{licence}</AutoDir>
                        </small>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <EmptyDetail
                icon={ExternalLink}
                title={text.noSources}
                description={text.noSourcesHint}
              />
            ))}
          {activeTab === "files" && (
            <EmptyDetail icon={FileText} title={text.filesTitle} description={text.filesHint} />
          )}
          {activeTab === "ratings" &&
            (ratingFailed ? (
              <div className="skill-detail-rating" role="status">
                <Star size={20} />
                <span>{text.ratingsUnavailable}</span>
              </div>
            ) : (
              <div className="skill-detail-rating" role="status">
                <Star size={20} />
                <strong>
                  {rating?.average_score == null
                    ? text.noAverage
                    : text.average(rating.average_score)}
                </strong>
                <span>{text.ratingCount(rating?.rating_count ?? 0)}</span>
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
