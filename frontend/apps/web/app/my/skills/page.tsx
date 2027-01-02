"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ArrowLeft, CirclePlus, Code2, Search, Sparkles, UserRound } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import LanguageToggle from "@/components/language-toggle";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import {
  ApiRequestError,
  classifyThrown,
  errorLine,
  type ApiErrorInfo,
  type ErrorContext,
} from "@/lib/api/errors";
import { registryApi, type RegistrySkill } from "@/lib/api/registry";
import { useI18n } from "@/lib/i18n/client";
import { intlLocale } from "@/lib/i18n/config";
import { loadWizardWork, maxProjects, type WizardItem } from "@/lib/wizard-work";

const registry = registryApi(createApiClient());

// The Registry returns one page; paging comes when users have more skills than this.
const pageSize = 100;

const statuses = [
  "queued",
  "running",
  "needs_input",
  "awaiting_decision",
  "completed",
  "blocked",
  "failed",
  "retry_later",
  "unknown",
] as const;
type Status = (typeof statuses)[number];
type Action = "progress" | "questions" | "result" | "details";

function useDateFormat() {
  const { locale } = useI18n();
  return useMemo(
    () => new Intl.DateTimeFormat(intlLocale[locale], { dateStyle: "medium" }),
    [locale],
  );
}

/** How each design run status looks, and the page that continues from it. */
const runViews: Record<Status, { tone: string; action?: Action }> = {
  queued: { tone: "is-draft", action: "progress" },
  running: { tone: "is-draft", action: "progress" },
  needs_input: { tone: "is-action", action: "questions" },
  // No action: the reuse decision page is not connected to the API yet.
  awaiting_decision: { tone: "is-action" },
  completed: { tone: "is-ready", action: "result" },
  blocked: { tone: "is-stopped", action: "details" },
  failed: { tone: "is-stopped", action: "details" },
  retry_later: { tone: "is-stopped", action: "details" },
  unknown: { tone: "is-draft" },
};

function actionHref(action: Action, runId: string) {
  const id = encodeURIComponent(runId);
  if (action === "questions") return `/skills/requests/${id}/questions`;
  if (action === "result") return `/skills/jobs/${id}/result`;
  return `/skills/jobs/${id}`;
}

async function loadRegistrySkills(signal: AbortSignal): Promise<RegistrySkill[]> {
  const { data, error, response } = await registry.listMine({ limit: pageSize, offset: 0 }, signal);
  if (!response.ok || error || !data) {
    throw new ApiRequestError("Registry request failed", response.status, error);
  }
  return data;
}

/** One section's data: loading, then the data or the error text. A 401 goes to sign-in. */
function useSection<T>(load: (signal: AbortSignal) => Promise<T>, context: ErrorContext) {
  const router = useRouter();
  const { locale } = useI18n();
  // The failure, not its text, so the message follows a language switch.
  const [state, setState] = useState<{ data: T | null; failure: ApiErrorInfo | null }>({
    data: null,
    failure: null,
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ data, failure: null });
      },
      (caught: unknown) => {
        if (controller.signal.aborted) return;
        const info = classifyThrown(caught);
        if (info.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return;
        }
        setState({ data: null, failure: info });
      },
    );
    return () => controller.abort();
  }, [load, context, router, attempt]);

  function retry() {
    setState({ data: null, failure: null });
    setAttempt((value) => value + 1);
  }

  const error = state.failure ? errorLine(state.failure, context, { locale }) : "";
  return { data: state.data, error, loading: state.data === null && !state.failure, retry };
}

function Notice({
  role,
  title,
  children,
}: {
  role: "status" | "alert";
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="my-skills-empty" role={role}>
      <span>
        <Code2 size={21} aria-hidden="true" />
      </span>
      <h3>{title}</h3>
      {children}
    </div>
  );
}

function SectionHeading({ id, title, count }: { id: string; title: string; count?: number }) {
  const { formatNumber } = useI18n();
  return (
    <div className="my-skills-results-heading">
      <h2 id={id}>{title}</h2>
      {count ? <span>{formatNumber(count)}</span> : null}
    </div>
  );
}

function WorkCard({ item }: { item: WizardItem }) {
  const { t } = useI18n();
  const dateFormat = useDateFormat();
  // The Backend can add a status before this page knows it.
  const status = (
    (statuses as readonly string[]).includes(item.run.status) ? item.run.status : "unknown"
  ) as Status;
  const { tone, action } = runViews[status];
  const titleId = `work-${item.projectId}`;
  return (
    <article className="my-skills-card">
      <span className="my-skills-card-icon">
        <Sparkles size={19} aria-hidden="true" />
      </span>
      <div className="my-skills-card-main">
        <div className="my-skills-card-title">
          <AutoDir as="h3" id={titleId} className="my-skills-project-title">
            {item.name}
          </AutoDir>
          <span className={`my-skills-status ${tone}`}>{t(`mySkills.status.${status}`)}</span>
        </div>
        <div className="my-skills-card-meta">
          <span>
            {t("mySkills.work.updated")} {dateFormat.format(new Date(item.run.updated_at))}
          </span>
        </div>
      </div>
      {action && (
        <div className="my-skills-card-actions">
          <Link href={actionHref(action, item.run.id)} aria-describedby={titleId}>
            {t(`mySkills.action.${action}`)}
          </Link>
        </div>
      )}
    </article>
  );
}

function SkillCard({ skill }: { skill: RegistrySkill }) {
  const { t } = useI18n();
  const dateFormat = useDateFormat();
  const titleId = `skill-${skill.id}`;
  return (
    <article className="my-skills-card">
      <span className="my-skills-card-icon">
        <Code2 size={19} aria-hidden="true" />
      </span>
      <div className="my-skills-card-main">
        <div className="my-skills-card-title">
          <AutoDir as="h3" id={titleId}>
            {skill.name}
          </AutoDir>
          <span className={`my-skills-status ${skill.is_public ? "is-ready" : "is-draft"}`}>
            {skill.is_public ? t("mySkills.skills.public") : t("mySkills.skills.private")}
          </span>
        </div>
        {skill.description ? (
          <AutoDir as="p">{skill.description}</AutoDir>
        ) : (
          <p>{t("mySkills.skills.noDescription")}</p>
        )}
        <div className="my-skills-card-meta">
          <span>
            {t("mySkills.skills.created")} {dateFormat.format(new Date(skill.created_at))}
          </span>
        </div>
      </div>
      <div className="my-skills-card-actions">
        <Link href={`/library/${encodeURIComponent(skill.id)}`} aria-describedby={titleId}>
          {t("mySkills.skills.details")}
        </Link>
      </div>
    </article>
  );
}

export default function MySkillsPage() {
  const { t } = useI18n();
  const work = useSection(loadWizardWork, "load_my_projects");
  const skills = useSection(loadRegistrySkills, "load_my_skills");
  const [query, setQuery] = useState("");
  const [visibility, setVisibility] = useState<"all" | "public" | "private">("all");

  const visibleSkills = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase("ar");
    return (skills.data ?? [])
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
  }, [query, skills.data, visibility]);

  const noWork = work.data !== null && !work.data.items.length && !work.data.failed;
  const noSkills = skills.data !== null && !skills.data.length;

  return (
    <main className="my-skills-page">
      <header className="my-skills-topbar">
        <div className="topbar-actions">
          <Link className="my-skills-back" href="/">
            <ArrowLeft size={17} className="flip-rtl" /> {t("mySkills.home")}
          </Link>
          <LanguageToggle />
          <Link className="my-skills-back" href="/account">
            <UserRound size={17} aria-hidden="true" /> {t("mySkills.account")}
          </Link>
        </div>
        <Link className="my-skills-brand" href="/" aria-label={t("common.homeLabel")}>
          <span className="my-skills-brand-mark">
            <Sparkles size={17} />
          </span>
          <span dir="ltr">
            skillforge<span className="brand-period">.</span>
          </span>
        </Link>
      </header>

      <section
        className="my-skills-content"
        aria-labelledby="my-skills-title"
        aria-busy={work.loading || skills.loading}
      >
        <div className="my-skills-heading">
          <div>
            <span className="my-skills-eyebrow">
              <Code2 size={15} /> {t("mySkills.eyebrow")}
            </span>
            <h1 id="my-skills-title">{t("mySkills.title")}</h1>
            <p>{t("mySkills.lead")}</p>
          </div>
          <Link className="my-skills-create" href="/skills/new">
            <CirclePlus size={17} /> {t("mySkills.create")}
          </Link>
        </div>

        {noWork && noSkills ? (
          <Notice role="status" title={t("mySkills.empty")}>
            <p>{t("mySkills.emptyHint")}</p>
            <Link href="/skills/new">{t("mySkills.create")}</Link>
          </Notice>
        ) : (
          <>
            <section className="my-skills-section" aria-labelledby="my-work-title">
              <SectionHeading
                id="my-work-title"
                title={t("mySkills.work.title")}
                count={work.data?.items.length}
              />
              {work.loading ? (
                <Notice role="status" title={t("mySkills.work.loading")} />
              ) : work.error ? (
                <Notice role="alert" title={work.error}>
                  <button type="button" onClick={work.retry}>
                    {t("mySkills.retry")}
                  </button>
                </Notice>
              ) : noWork ? (
                <Notice role="status" title={t("mySkills.work.empty")}>
                  <Link href="/skills/new">{t("mySkills.create")}</Link>
                </Notice>
              ) : (
                <>
                  <div className="my-skills-list">
                    {work.data?.items.map((item) => (
                      <WorkCard item={item} key={item.projectId} />
                    ))}
                  </div>
                  {work.data?.failed ? (
                    <p className="my-skills-note" role="alert">
                      {t("mySkills.work.partial")}{" "}
                      <button type="button" onClick={work.retry}>
                        {t("mySkills.retry")}
                      </button>
                    </p>
                  ) : null}
                </>
              )}
              {work.data?.capped && (
                <p className="my-skills-note">
                  {t("mySkills.work.capped", { count: maxProjects })}
                </p>
              )}
            </section>

            {/* Wizard runs make no Registry skill, so an empty Registry is not worth a section. */}
            {!noSkills && (
              <section className="my-skills-section" aria-labelledby="my-registry-title">
                <SectionHeading
                  id="my-registry-title"
                  title={t("mySkills.skills.title")}
                  count={skills.data?.length}
                />
                {skills.loading ? (
                  <Notice role="status" title={t("mySkills.skills.loading")} />
                ) : skills.error ? (
                  <Notice role="alert" title={skills.error}>
                    <button type="button" onClick={skills.retry}>
                      {t("mySkills.retry")}
                    </button>
                  </Notice>
                ) : (
                  <>
                    <div className="my-skills-toolbar">
                      <label className="my-skills-search">
                        <Search size={17} aria-hidden="true" />
                        <span className="sr-only">{t("mySkills.skills.searchLabel")}</span>
                        <input
                          dir="auto"
                          value={query}
                          onChange={(event) => setQuery(event.target.value)}
                          placeholder={t("mySkills.skills.searchPlaceholder")}
                        />
                      </label>
                      <label className="my-skills-filter">
                        <span>{t("mySkills.skills.visibility")}</span>
                        <select
                          value={visibility}
                          onChange={(event) =>
                            setVisibility(event.target.value as typeof visibility)
                          }
                        >
                          <option value="all">{t("mySkills.skills.all")}</option>
                          <option value="public">{t("mySkills.skills.public")}</option>
                          <option value="private">{t("mySkills.skills.private")}</option>
                        </select>
                      </label>
                    </div>
                    {visibleSkills.length ? (
                      <div className="my-skills-list">
                        {visibleSkills.map((skill) => (
                          <SkillCard skill={skill} key={skill.id} />
                        ))}
                      </div>
                    ) : (
                      <Notice role="status" title={t("mySkills.skills.noMatches")}>
                        <p>{t("mySkills.skills.noMatchesHint")}</p>
                      </Notice>
                    )}
                  </>
                )}
              </section>
            )}
          </>
        )}
      </section>
    </main>
  );
}
