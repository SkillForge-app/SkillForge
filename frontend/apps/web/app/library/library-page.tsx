"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { BookOpen, Search, Sparkles } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import LanguageToggle from "@/components/language-toggle";
import { createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine, type ApiErrorInfo } from "@/lib/api/errors";
import { registryApi, type RegistrySkill } from "@/lib/api/registry";
import { useI18n } from "@/lib/i18n/client";
import { intlLocale } from "@/lib/i18n/config";

const registry = registryApi(createApiClient());

// The Registry returns one page; paging comes when the library is big enough to need it.
const pageSize = 100;
const searchDelayMs = 250;

/** A failed Registry call, classified. */
class FailedLoad extends Error {
  constructor(readonly info: ApiErrorInfo) {
    super("library load failed");
  }
}

export default function LibraryPage() {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"relevant" | "newest">("relevant");
  const [skills, setSkills] = useState<RegistrySkill[]>([]);
  const [loading, setLoading] = useState(true);
  // Kept as the failure, not its text, so the message follows a language switch.
  const [failure, setFailure] = useState<ApiErrorInfo | null>(null);
  const { locale, t, plural } = useI18n();
  const error = failure ? errorLine(failure, "load_library", { locale }) : "";
  const dateFormat = useMemo(
    () => new Intl.DateTimeFormat(intlLocale[locale], { dateStyle: "medium" }),
    [locale],
  );

  useEffect(() => {
    const controller = new AbortController();
    const search = query.trim();
    const timer = window.setTimeout(
      () => void loadSkills(controller.signal),
      search ? searchDelayMs : 0,
    );

    async function loadSkills(signal: AbortSignal) {
      setLoading(true);
      setFailure(null);
      try {
        const result = search
          ? await registry.searchPublic({ q: search, limit: pageSize, offset: 0 }, signal)
          : await registry.listPublic({ limit: pageSize, offset: 0 }, signal);
        if (!result.response.ok || result.error || !result.data) {
          throw new FailedLoad(classifyApiError(result.response, result.error));
        }
        setSkills(result.data);
      } catch (caught) {
        if (signal.aborted) return;
        setFailure(caught instanceof FailedLoad ? caught.info : classifyThrown(caught));
        setSkills([]);
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  const visibleSkills = useMemo(() => {
    if (sort === "relevant") return skills;
    return [...skills].sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [skills, sort]);

  return (
    <main className="skill-library-page">
      <header className="skill-library-topbar">
        <Link className="skill-library-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="skill-library-brand-mark">
            <Sparkles size={18} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="topbar-actions">
          <LanguageToggle />
          <Link className="skill-library-back" href="/skills/new">
            {t("library.create")}
          </Link>
        </div>
      </header>

      <section
        className="skill-library-content"
        aria-labelledby="library-title"
        aria-busy={loading}
      >
        <div className="skill-library-heading">
          <span className="skill-library-eyebrow">
            <BookOpen size={15} /> {t("library.eyebrow")}
          </span>
          <h1 id="library-title">{t("library.title")}</h1>
          <p>{t("library.lead")}</p>
        </div>

        <div className="skill-library-toolbar skill-library-toolbar-api">
          <label className="skill-library-search">
            <Search size={17} aria-hidden="true" />
            <span className="sr-only">{t("library.searchLabel")}</span>
            <input
              type="search"
              dir="auto"
              value={query}
              maxLength={300}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t("library.searchPlaceholder")}
            />
          </label>
          <label className="skill-library-filter">
            <span>{t("library.sort")}</span>
            <select value={sort} onChange={(event) => setSort(event.target.value as typeof sort)}>
              <option value="relevant">{t("library.sortRelevant")}</option>
              <option value="newest">{t("library.sortNewest")}</option>
            </select>
          </label>
        </div>

        <div className="skill-library-results-heading" aria-live="polite">
          <h2>{t("library.results")}</h2>
          {!loading && !error && <span>{plural("library.count", visibleSkills.length)}</span>}
        </div>

        {loading ? (
          <div className="skill-library-empty" role="status">
            {t("library.loading")}
          </div>
        ) : error ? (
          <div className="skill-library-empty" role="alert">
            {error}
          </div>
        ) : visibleSkills.length ? (
          <div className="skill-library-grid">
            {visibleSkills.map((skill) => (
              <article className="skill-library-card" key={skill.id}>
                <div className="skill-library-card-topline">
                  <span className="skill-library-category">{t("library.publicSkill")}</span>
                  <span className="skill-library-version">
                    {dateFormat.format(new Date(skill.created_at))}
                  </span>
                </div>
                <AutoDir as="h3">{skill.name}</AutoDir>
                {skill.description ? (
                  <AutoDir as="p" className="skill-library-summary">
                    {skill.description}
                  </AutoDir>
                ) : (
                  <p className="skill-library-summary">{t("library.noDescription")}</p>
                )}
                <div className="skill-library-card-footer">
                  <span>{skill.is_public ? t("library.published") : t("library.unpublished")}</span>
                  <Link href={`/library/${encodeURIComponent(skill.id)}`}>
                    {t("library.details")}
                  </Link>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <div className="skill-library-empty" role="status">
            <Search size={22} />
            <h3>{query.trim() ? t("library.noResults") : t("library.emptyRegistry")}</h3>
            <p>{t("library.emptyHint")}</p>
          </div>
        )}
      </section>
    </main>
  );
}
