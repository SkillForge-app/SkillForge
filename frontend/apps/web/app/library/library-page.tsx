"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { BookOpen, Search, Sparkles } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import { createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine } from "@/lib/api/errors";
import { registryApi, type RegistrySkill } from "@/lib/api/registry";

const registry = registryApi(createApiClient());

// The Registry returns one page; paging comes when the library is big enough to need it.
const pageSize = 100;
const searchDelayMs = 250;

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "SkillForge — الرئيسية",
  create: "أنشئ مهارة",
  eyebrow: "مكتبة SkillForge",
  title: "اكتشف المهارات المنشورة",
  lead: "ابحث في المهارات العامة المنشورة على SkillForge.",
  searchLabel: "ابحث في المكتبة",
  searchPlaceholder: "ابحث بالاسم أو الوصف…",
  sort: "الترتيب",
  sortRelevant: "الأكثر صلة",
  sortNewest: "الأحدث",
  results: "المهارات",
  count: (count: number) => (count === 1 ? "مهارة واحدة" : `${count} مهارات`),
  loading: "جارٍ تحميل المهارات…",
  publicSkill: "مهارة عامة",
  noDescription: "لا يوجد وصف لهذه المهارة.",
  published: "منشورة",
  unpublished: "غير منشورة",
  details: "التفاصيل",
  noResults: "مفيش نتائج للبحث ده",
  emptyRegistry: "لسه مفيش مهارات منشورة",
  emptyHint: "جرّب كلمة بحث تانية أو ارجع للمكتبة بعدين.",
};

/** An error whose message is already the text to show. */
class ShownError extends Error {}

const dateFormat = new Intl.DateTimeFormat("ar-EG", { dateStyle: "medium" });

export default function LibraryPage() {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"relevant" | "newest">("relevant");
  const [skills, setSkills] = useState<RegistrySkill[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const search = query.trim();
    const timer = window.setTimeout(
      () => void loadSkills(controller.signal),
      search ? searchDelayMs : 0,
    );

    async function loadSkills(signal: AbortSignal) {
      setLoading(true);
      setError("");
      try {
        const result = search
          ? await registry.searchPublic({ q: search, limit: pageSize, offset: 0 }, signal)
          : await registry.listPublic({ limit: pageSize, offset: 0 }, signal);
        if (!result.response.ok || result.error || !result.data) {
          throw new ShownError(
            errorLine(classifyApiError(result.response, result.error), "load_library"),
          );
        }
        setSkills(result.data);
      } catch (caught) {
        if (signal.aborted) return;
        setError(
          caught instanceof ShownError
            ? caught.message
            : errorLine(classifyThrown(caught), "load_library"),
        );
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
    <main className="skill-library-page" dir="rtl">
      <header className="skill-library-topbar">
        <Link className="skill-library-brand" href="/" aria-label={text.home}>
          <span className="skill-library-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="skill-library-back" href="/skills/new">
          {text.create}
        </Link>
      </header>

      <section
        className="skill-library-content"
        aria-labelledby="library-title"
        aria-busy={loading}
      >
        <div className="skill-library-heading">
          <span className="skill-library-eyebrow">
            <BookOpen size={15} /> {text.eyebrow}
          </span>
          <h1 id="library-title">{text.title}</h1>
          <p>{text.lead}</p>
        </div>

        <div className="skill-library-toolbar skill-library-toolbar-api">
          <label className="skill-library-search">
            <Search size={17} aria-hidden="true" />
            <span className="sr-only">{text.searchLabel}</span>
            <input
              type="search"
              dir="auto"
              value={query}
              maxLength={300}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={text.searchPlaceholder}
            />
          </label>
          <label className="skill-library-filter">
            <span>{text.sort}</span>
            <select value={sort} onChange={(event) => setSort(event.target.value as typeof sort)}>
              <option value="relevant">{text.sortRelevant}</option>
              <option value="newest">{text.sortNewest}</option>
            </select>
          </label>
        </div>

        <div className="skill-library-results-heading" aria-live="polite">
          <h2>{text.results}</h2>
          {!loading && !error && <span>{text.count(visibleSkills.length)}</span>}
        </div>

        {loading ? (
          <div className="skill-library-empty" role="status">
            {text.loading}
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
                  <span className="skill-library-category">{text.publicSkill}</span>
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
                  <p className="skill-library-summary">{text.noDescription}</p>
                )}
                <div className="skill-library-card-footer">
                  <span>{skill.is_public ? text.published : text.unpublished}</span>
                  <Link href={`/library/${encodeURIComponent(skill.id)}`}>{text.details}</Link>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <div className="skill-library-empty" role="status">
            <Search size={22} />
            <h3>{query.trim() ? text.noResults : text.emptyRegistry}</h3>
            <p>{text.emptyHint}</p>
          </div>
        )}
      </section>
    </main>
  );
}
