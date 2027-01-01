"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, CirclePlus, Code2, Search, Sparkles } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { classifyApiError, classifyThrown, errorLine } from "@/lib/api/errors";
import { registryApi, type RegistrySkill } from "@/lib/api/registry";

const registry = registryApi(createApiClient());

// The Registry returns one page; paging comes when users have more skills than this.
const pageSize = 100;

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  home: "الرئيسية",
  homeLabel: "SkillForge — الرئيسية",
  eyebrow: "مساحة العمل",
  title: "مهاراتي",
  lead: "مهاراتك المنشورة والخاصة من حسابك.",
  create: "أنشئ مهارة",
  searchLabel: "ابحث في مهاراتي",
  searchPlaceholder: "ابحث بالاسم أو الوصف…",
  visibility: "الظهور",
  all: "الكل",
  public: "منشورة",
  private: "خاصة",
  loading: "جارٍ تحميل مهاراتك…",
  retry: "حاول تاني",
  noDescription: "لا يوجد وصف لهذه المهارة.",
  created: "أُنشئت",
  details: "عرض التفاصيل",
  noMatches: "مفيش مهارات مطابقة",
  noMatchesHint: "غيّر البحث أو فلتر الظهور.",
  empty: "لسه ما أنشأتش مهارات",
  emptyHint: "أنشئ أول مهارة وراجعها من هنا.",
};

/** An error whose message is already the text to show. */
class ShownError extends Error {}

const dateFormat = new Intl.DateTimeFormat("ar-EG", { dateStyle: "medium" });

export default function MySkillsPage() {
  const router = useRouter();
  const [skills, setSkills] = useState<RegistrySkill[]>([]);
  const [query, setQuery] = useState("");
  const [visibility, setVisibility] = useState<"all" | "public" | "private">("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    async function loadSkills() {
      try {
        const result = await registry.listMine({ limit: pageSize, offset: 0 }, controller.signal);
        if (!result.response.ok || result.error || !result.data) {
          if (result.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new ShownError(
            errorLine(classifyApiError(result.response, result.error), "load_my_skills"),
          );
        }
        setSkills(result.data);
      } catch (caught) {
        if (controller.signal.aborted) return;
        setError(
          caught instanceof ShownError
            ? caught.message
            : errorLine(classifyThrown(caught), "load_my_skills"),
        );
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void loadSkills();
    return () => controller.abort();
  }, [router, attempt]);

  function retry() {
    setError("");
    setLoading(true);
    setAttempt((value) => value + 1);
  }

  const visibleSkills = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase("ar");
    return skills
      .filter((skill) => {
        const matchesQuery =
          !normalizedQuery ||
          `${skill.name} ${skill.description ?? ""}`
            .toLocaleLowerCase("ar")
            .includes(normalizedQuery);
        const matchesVisibility =
          visibility === "all" || (visibility === "public" ? skill.is_public : !skill.is_public);
        return matchesQuery && matchesVisibility;
      })
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [query, skills, visibility]);

  return (
    <main className="my-skills-page" dir="rtl">
      <header className="my-skills-topbar">
        <Link className="my-skills-back" href="/">
          <ArrowRight size={17} /> {text.home}
        </Link>
        <Link className="my-skills-brand" href="/" aria-label={text.homeLabel}>
          <span className="my-skills-brand-mark">
            <Sparkles size={17} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
      </header>

      <section className="my-skills-content" aria-labelledby="my-skills-title" aria-busy={loading}>
        <div className="my-skills-heading">
          <div>
            <span className="my-skills-eyebrow">
              <Code2 size={15} /> {text.eyebrow}
            </span>
            <h1 id="my-skills-title">{text.title}</h1>
            <p>{text.lead}</p>
          </div>
          <Link className="my-skills-create" href="/skills/new">
            <CirclePlus size={17} /> {text.create}
          </Link>
        </div>

        <div className="my-skills-toolbar">
          <label className="my-skills-search">
            <Search size={17} aria-hidden="true" />
            <span className="sr-only">{text.searchLabel}</span>
            <input
              dir="auto"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={text.searchPlaceholder}
            />
          </label>
          <label className="my-skills-filter">
            <span>{text.visibility}</span>
            <select
              value={visibility}
              onChange={(event) => setVisibility(event.target.value as typeof visibility)}
            >
              <option value="all">{text.all}</option>
              <option value="public">{text.public}</option>
              <option value="private">{text.private}</option>
            </select>
          </label>
        </div>

        {loading ? (
          <div className="my-skills-empty" role="status">
            <span>
              <Code2 size={21} />
            </span>
            <h3>{text.loading}</h3>
          </div>
        ) : error ? (
          <div className="my-skills-empty" role="alert">
            <span>
              <Code2 size={21} />
            </span>
            <h3>{error}</h3>
            <button type="button" onClick={retry}>
              {text.retry}
            </button>
          </div>
        ) : visibleSkills.length ? (
          <div className="my-skills-grid">
            {visibleSkills.map((skill) => (
              <article className="my-skills-card" key={skill.id}>
                <div className="my-skills-card-main">
                  <div className="my-skills-card-title">
                    <AutoDir as="h3">{skill.name}</AutoDir>
                    <span
                      className={`my-skills-status ${skill.is_public ? "is-ready" : "is-draft"}`}
                    >
                      {skill.is_public ? text.public : text.private}
                    </span>
                  </div>
                  {skill.description ? (
                    <AutoDir as="p">{skill.description}</AutoDir>
                  ) : (
                    <p>{text.noDescription}</p>
                  )}
                  <div className="my-skills-card-meta">
                    <span>
                      {text.created} {dateFormat.format(new Date(skill.created_at))}
                    </span>
                  </div>
                  <div className="my-skills-card-actions">
                    <Link href={`/library/${encodeURIComponent(skill.id)}`}>{text.details}</Link>
                  </div>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <div className="my-skills-empty" role="status">
            <span>
              <Code2 size={21} />
            </span>
            <h3>{skills.length ? text.noMatches : text.empty}</h3>
            <p>{skills.length ? text.noMatchesHint : text.emptyHint}</p>
            {!skills.length && <Link href="/skills/new">{text.create}</Link>}
          </div>
        )}
      </section>
    </main>
  );
}
