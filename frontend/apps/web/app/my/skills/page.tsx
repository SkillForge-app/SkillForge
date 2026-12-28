"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, CirclePlus, Code2, Search, Sparkles } from "lucide-react";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { registryApi, type RegistrySkill } from "@/lib/api/registry";

const registry = registryApi(createApiClient());

export default function MySkillsPage() {
  const router = useRouter();
  const [skills, setSkills] = useState<RegistrySkill[]>([]);
  const [query, setQuery] = useState("");
  const [visibility, setVisibility] = useState<"all" | "public" | "private">("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function loadSkills() {
      try {
        const result = await registry.listMine({ limit: 100, offset: 0 }, controller.signal);
        if (!result.response.ok || result.error || !result.data) {
          if (result.response.status === 401) {
            clearAccessToken();
            router.replace("/auth/sign-in");
            return;
          }
          throw new Error("ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ù…Ù‡Ø§Ø±Ø§ØªÙƒ.");
        }
        setSkills(result.data);
      } catch (loadError) {
        if (controller.signal.aborted) return;
        setError(loadError instanceof Error ? loadError.message : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ù…Ù‡Ø§Ø±Ø§ØªÙƒ.");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void loadSkills();
    return () => controller.abort();
  }, [router]);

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
          <ArrowRight size={17} /> Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©
        </Link>
        <Link className="my-skills-brand" href="/" aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©">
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
              <Code2 size={15} /> Ù…Ø³Ø§Ø­Ø© Ø§Ù„Ø¹Ù…Ù„
            </span>
            <h1 id="my-skills-title">Ù…Ù‡Ø§Ø±Ø§ØªÙŠ</h1>
            <p>Ù…Ù‡Ø§Ø±Ø§ØªÙƒ Ø§Ù„Ù…Ù†Ø´ÙˆØ±Ø© ÙˆØ§Ù„Ø®Ø§ØµØ© Ù…Ù† Ø­Ø³Ø§Ø¨Ùƒ.</p>
          </div>
          <Link className="my-skills-create" href="/skills/new">
            <CirclePlus size={17} /> Ø£Ù†Ø´Ø¦ Ù…Ù‡Ø§Ø±Ø©
          </Link>
        </div>

        <div className="my-skills-toolbar">
          <label className="my-skills-search">
            <Search size={17} aria-hidden="true" />
            <span className="sr-only">Ø§Ø¨Ø­Ø« ÙÙŠ Ù…Ù‡Ø§Ø±Ø§ØªÙŠ</span>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Ø§Ø¨Ø­Ø« Ø¨Ø§Ù„Ø§Ø³Ù… Ø£Ùˆ Ø§Ù„ÙˆØµÙâ€¦"
            />
          </label>
          <label className="my-skills-filter">
            <span>Ø§Ù„Ø¸Ù‡ÙˆØ±</span>
            <select
              value={visibility}
              onChange={(event) => setVisibility(event.target.value as typeof visibility)}
            >
              <option value="all">Ø§Ù„ÙƒÙ„</option>
              <option value="public">Ù…Ù†Ø´ÙˆØ±Ø©</option>
              <option value="private">Ø®Ø§ØµØ©</option>
            </select>
          </label>
        </div>

        {loading ? (
          <div className="my-skills-empty" role="status">
            <span>
              <Code2 size={21} />
            </span>
            <h3>Ø¬Ø§Ø±Ù ØªØ­Ù…ÙŠÙ„ Ù…Ù‡Ø§Ø±Ø§ØªÙƒâ€¦</h3>
          </div>
        ) : error ? (
          <div className="my-skills-empty" role="alert">
            <span>
              <Code2 size={21} />
            </span>
            <h3>{error}</h3>
            <Link href="/auth/sign-in">ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„</Link>
          </div>
        ) : visibleSkills.length ? (
          <div className="my-skills-grid">
            {visibleSkills.map((skill) => (
              <article className="my-skills-card" key={skill.id}>
                <div className="my-skills-card-main">
                  <div className="my-skills-card-title">
                    <h3>{skill.name}</h3>
                    <span
                      className={`my-skills-status ${skill.is_public ? "is-ready" : "is-draft"}`}
                    >
                      {skill.is_public ? "Ù…Ù†Ø´ÙˆØ±Ø©" : "Ø®Ø§ØµØ©"}
                    </span>
                  </div>
                  <p>{skill.description || "Ù„Ø§ ÙŠÙˆØ¬Ø¯ ÙˆØµÙ Ù„Ù‡Ø°Ù‡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©."}</p>
                  <div className="my-skills-card-meta">
                    <span>
                      Ø£ÙÙ†Ø´Ø¦Øª{" "}
                      {new Intl.DateTimeFormat("ar-EG", { dateStyle: "medium" }).format(
                        new Date(skill.created_at),
                      )}
                    </span>
                  </div>
                  <div className="my-skills-card-actions">
                    <Link href={`/library/${encodeURIComponent(skill.id)}`}>Ø¹Ø±Ø¶ Ø§Ù„ØªÙØ§ØµÙŠÙ„</Link>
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
            <h3>{skills.length ? "Ù…ÙÙŠØ´ Ù…Ù‡Ø§Ø±Ø§Øª Ù…Ø·Ø§Ø¨Ù‚Ø©" : "Ù„Ø³Ù‡ Ù…Ø§ Ø£Ù†Ø´Ø£ØªØ´ Ù…Ù‡Ø§Ø±Ø§Øª"}</h3>
            <p>{skills.length ? "ØºÙŠÙ‘Ø± Ø§Ù„Ø¨Ø­Ø« Ø£Ùˆ ÙÙ„ØªØ± Ø§Ù„Ø¸Ù‡ÙˆØ±." : "Ø£Ù†Ø´Ø¦ Ø£ÙˆÙ„ Ù…Ù‡Ø§Ø±Ø© ÙˆØ±Ø§Ø¬Ø¹Ù‡Ø§ Ù…Ù† Ù‡Ù†Ø§."}</p>
            {!skills.length && <Link href="/skills/new">Ø£Ù†Ø´Ø¦ Ù…Ù‡Ø§Ø±Ø©</Link>}
          </div>
        )}
      </section>
    </main>
  );
}
