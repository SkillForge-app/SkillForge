"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { BookOpen, Search, Sparkles } from "lucide-react";
import { createApiClient } from "@/lib/api/client";
import { registryApi, type RegistrySkill } from "@/lib/api/registry";

const registry = registryApi(createApiClient());

export default function LibraryPage() {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"relevant" | "newest">("relevant");
  const [skills, setSkills] = useState<RegistrySkill[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const initialQuery = new URLSearchParams(window.location.search).get("q");
    if (initialQuery) setQuery(initialQuery.slice(0, 300));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(
      () => {
        void loadSkills(controller.signal);
      },
      query.trim() ? 250 : 0,
    );

    async function loadSkills(signal: AbortSignal) {
      setLoading(true);
      setError("");
      try {
        const result = query.trim()
          ? await registry.searchPublic({ q: query.trim(), limit: 100, offset: 0 }, signal)
          : await registry.listPublic({ limit: 100, offset: 0 }, signal);
        if (!result.response.ok || result.error || !result.data) {
          throw new Error("ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ù…ÙƒØªØ¨Ø© Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª.");
        }
        setSkills(result.data);
      } catch (loadError) {
        if (signal.aborted) return;
        setError(loadError instanceof Error ? loadError.message : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ù…ÙƒØªØ¨Ø© Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª.");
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
        <Link className="skill-library-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
          <span className="skill-library-brand-mark">
            <Sparkles size={18} />
          </span>
          <span>
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
        <Link className="skill-library-back" href="/skills/new">
          Ø£Ù†Ø´Ø¦ Ù…Ù‡Ø§Ø±Ø©
        </Link>
      </header>

      <section className="skill-library-content" aria-labelledby="library-title">
        <div className="skill-library-heading">
          <span className="skill-library-eyebrow">
            <BookOpen size={15} /> Ù…ÙƒØªØ¨Ø© SkillForge
          </span>
          <h1 id="library-title">Ø§ÙƒØªØ´Ù Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª Ø§Ù„Ù…Ù†Ø´ÙˆØ±Ø©</h1>
          <p>Ø§Ø¨Ø­Ø« ÙÙŠ Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª Ø§Ù„Ø¹Ø§Ù…Ø© Ø§Ù„Ù…Ù†Ø´ÙˆØ±Ø© Ø¹Ù„Ù‰ SkillForge.</p>
        </div>

        <div className="skill-library-toolbar skill-library-toolbar-api">
          <label className="skill-library-search">
            <Search size={17} aria-hidden="true" />
            <span className="sr-only">Ø§Ø¨Ø­Ø« ÙÙŠ Ø§Ù„Ù…ÙƒØªØ¨Ø©</span>
            <input
              type="search"
              value={query}
              maxLength={300}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Ø§Ø¨Ø­Ø« Ø¨Ø§Ù„Ø§Ø³Ù… Ø£Ùˆ Ø§Ù„ÙˆØµÙâ€¦"
            />
          </label>
          <label className="skill-library-filter">
            <span>Ø§Ù„ØªØ±ØªÙŠØ¨</span>
            <select value={sort} onChange={(event) => setSort(event.target.value as typeof sort)}>
              <option value="relevant">Ø§Ù„Ø£ÙƒØ«Ø± ØµÙ„Ø©</option>
              <option value="newest">Ø§Ù„Ø£Ø­Ø¯Ø«</option>
            </select>
          </label>
        </div>

        <div className="skill-library-results-heading" aria-live="polite">
          <h2>Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª</h2>
          {!loading && <span>{visibleSkills.length} Ù…Ù‡Ø§Ø±Ø§Øª</span>}
        </div>

        {loading ? (
          <div className="skill-library-empty" role="status">
            Ø¬Ø§Ø±Ù ØªØ­Ù…ÙŠÙ„ Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øªâ€¦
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
                  <span className="skill-library-category">Ù…Ù‡Ø§Ø±Ø© Ø¹Ø§Ù…Ø©</span>
                  <span className="skill-library-version">
                    {new Intl.DateTimeFormat("ar-EG", { dateStyle: "medium" }).format(
                      new Date(skill.created_at),
                    )}
                  </span>
                </div>
                <h3>{skill.name}</h3>
                <p className="skill-library-summary">
                  {skill.description || "Ù„Ø§ ÙŠÙˆØ¬Ø¯ ÙˆØµÙ Ù„Ù‡Ø°Ù‡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©."}
                </p>
                <div className="skill-library-card-footer">
                  <span>{skill.is_public ? "Ù…Ù†Ø´ÙˆØ±Ø©" : "ØºÙŠØ± Ù…Ù†Ø´ÙˆØ±Ø©"}</span>
                  <Link href={`/library/${encodeURIComponent(skill.id)}`}>Ø§Ù„ØªÙØ§ØµÙŠÙ„</Link>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <div className="skill-library-empty" role="status">
            <Search size={22} />
            <h3>{query.trim() ? "Ù…ÙÙŠØ´ Ù†ØªØ§Ø¦Ø¬ Ù„Ù„Ø¨Ø­Ø« Ø¯Ù‡" : "Ù„Ø³Ù‡ Ù…ÙÙŠØ´ Ù…Ù‡Ø§Ø±Ø§Øª Ù…Ù†Ø´ÙˆØ±Ø©"}</h3>
            <p>Ø¬Ø±Ù‘Ø¨ ÙƒÙ„Ù…Ø© Ø¨Ø­Ø« ØªØ§Ù†ÙŠØ© Ø£Ùˆ Ø§Ø±Ø¬Ø¹ Ù„Ù„Ù…ÙƒØªØ¨Ø© Ø¨Ø¹Ø¯ÙŠÙ†.</p>
          </div>
        )}
      </section>
    </main>
  );
}
