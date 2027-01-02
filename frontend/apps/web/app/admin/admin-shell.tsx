"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, ShieldCheck, Sparkles } from "lucide-react";
import LanguageToggle from "@/components/language-toggle";
import { adminApi, type AdminApi } from "@/lib/api/admin";
import { clearAccessToken, createApiClient } from "@/lib/api/client";
import { classifyApiError, type ApiErrorInfo } from "@/lib/api/errors";
import { useI18n } from "@/lib/i18n/client";
import { intlLocale } from "@/lib/i18n/config";
import type { MessageKey } from "@/lib/i18n/translate";

export const pageSize = 20;

const defaultApi = adminApi(createApiClient());

type AdminContextValue = { api: AdminApi; adminId: string };
const AdminContext = createContext<AdminContextValue | null>(null);

/** The admin API and the signed-in admin's id. Only inside <AdminShell>. */
export function useAdmin(): AdminContextValue {
  const value = useContext(AdminContext);
  if (!value) throw new Error("useAdmin() outside <AdminShell>");
  return value;
}

/** A failed call, from an openapi-fetch result or a thrown fetch error. */
export type Failure = ApiErrorInfo;

export function failureOf(response: Response | null, body?: unknown): Failure {
  return classifyApiError(response, body);
}

/** The line for a failed list load or access check. */
export function failureKey(failure: Failure): MessageKey {
  if (failure.kind === "network") return "admin.errors.network";
  if (failure.kind === "unavailable") return "admin.errors.unavailable";
  if (failure.kind === "invalid") return "admin.errors.invalid";
  return "admin.errors.generic";
}

export function useDateTime() {
  const { locale } = useI18n();
  return useMemo(() => {
    const date = new Intl.DateTimeFormat(intlLocale[locale], { dateStyle: "medium" });
    const dateTime = new Intl.DateTimeFormat(intlLocale[locale], {
      dateStyle: "medium",
      timeStyle: "short",
    });
    return {
      date: (value: string) => date.format(new Date(value)),
      dateTime: (value: string) => dateTime.format(new Date(value)),
    };
  }, [locale]);
}

export function Notice({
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
        <ShieldCheck size={21} aria-hidden="true" />
      </span>
      <h3>{title}</h3>
      {children}
    </div>
  );
}

type Page<T> = { items: T[]; total: number; limit: number; offset: number };
type Loader<T> = (
  api: AdminApi,
  query: { limit: number; offset: number },
  signal: AbortSignal,
) => Promise<{ data?: Page<T>; error?: unknown; response: Response }>;

/**
 * One admin list: the current page, loading, the failure, and paging. A 401 goes to sign-in.
 * `key` resets to the first page when it changes (a filter).
 */
export function useAdminList<T>(load: Loader<T>, key = "") {
  const { api } = useAdmin();
  const router = useRouter();
  const [offset, setOffset] = useState({ key, value: 0 });
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{
    page: Page<T> | null;
    failure: Failure | null;
    for: string;
  }>({ page: null, failure: null, for: "" });

  const current = offset.key === key ? offset.value : 0;
  const request = `${key}|${current}|${attempt}`;

  useEffect(() => {
    const controller = new AbortController();
    load(api, { limit: pageSize, offset: current }, controller.signal).then(
      ({ data, error, response }) => {
        if (controller.signal.aborted) return;
        if (response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return;
        }
        if (!response.ok || error || !data) {
          setState({ page: null, failure: failureOf(response, error), for: request });
          return;
        }
        setState({ page: data, failure: null, for: request });
      },
      () => {
        if (!controller.signal.aborted)
          setState({ page: null, failure: failureOf(null), for: request });
      },
    );
    return () => controller.abort();
  }, [api, load, current, request, router]);

  const fresh = state.for === request;
  return {
    page: fresh ? state.page : null,
    failure: fresh ? state.failure : null,
    loading: !fresh,
    reload: useCallback(() => setAttempt((value) => value + 1), []),
    goTo: (value: number) => setOffset({ key, value: Math.max(0, value) }),
    /** Replace one item in place, after a change the Backend confirmed. */
    update: (change: (items: T[]) => T[]) =>
      setState((previous) =>
        previous.page
          ? { ...previous, page: { ...previous.page, items: change(previous.page.items) } }
          : previous,
      ),
  };
}

export function Pager({
  page,
  goTo,
}: {
  page: { total: number; limit: number; offset: number; items: unknown[] };
  goTo: (offset: number) => void;
}) {
  const { t, formatNumber } = useI18n();
  if (page.total <= page.limit && page.offset === 0) return null;
  const from = page.items.length ? page.offset + 1 : 0;
  const to = page.offset + page.items.length;
  return (
    <nav className="admin-pager" aria-label={t("admin.pager.label")}>
      <span>
        {t("admin.pager.range", {
          from: formatNumber(from),
          to: formatNumber(to),
          total: formatNumber(page.total),
        })}
      </span>
      <div className="my-skills-card-actions">
        <button
          type="button"
          onClick={() => goTo(page.offset - page.limit)}
          disabled={page.offset === 0}
        >
          <ChevronLeft size={15} className="flip-rtl" aria-hidden="true" />
          {t("admin.pager.previous")}
        </button>
        <button
          type="button"
          onClick={() => goTo(page.offset + page.limit)}
          disabled={to >= page.total}
        >
          {t("admin.pager.next")}
          <ChevronRight size={15} className="flip-rtl" aria-hidden="true" />
        </button>
      </div>
    </nav>
  );
}

/** A list section: its heading, then loading, the failure, empty, or the items and the pager. */
export function AdminList<T>({
  titleKey,
  emptyKey,
  list,
  children,
  toolbar,
  lead,
}: {
  titleKey: MessageKey;
  emptyKey: MessageKey;
  list: ReturnType<typeof useAdminList<T>>;
  children: (items: T[]) => ReactNode;
  toolbar?: ReactNode;
  lead?: string;
}) {
  const { t, formatNumber } = useI18n();
  return (
    <section
      className="my-skills-section"
      aria-labelledby="admin-list-title"
      aria-busy={list.loading}
    >
      <div className="my-skills-results-heading">
        <h2 id="admin-list-title">{t(titleKey)}</h2>
        {list.page ? <span>{formatNumber(list.page.total)}</span> : null}
      </div>
      {lead ? <p className="my-skills-note admin-lead">{lead}</p> : null}
      {toolbar}
      {list.loading ? (
        <Notice role="status" title={t("admin.loading")} />
      ) : list.failure ? (
        <Notice role="alert" title={t("admin.errors.load")}>
          <p>{t(failureKey(list.failure))}</p>
          <button type="button" onClick={list.reload}>
            {t("admin.retry")}
          </button>
        </Notice>
      ) : !list.page?.items.length ? (
        <Notice role="status" title={t(emptyKey)} />
      ) : (
        <>
          <div className="my-skills-list">{children(list.page.items)}</div>
          <Pager page={list.page} goTo={list.goTo} />
        </>
      )}
    </section>
  );
}

const tabs = [
  { href: "/admin/users", key: "admin.nav.users" },
  { href: "/admin/skills", key: "admin.nav.skills" },
  { href: "/admin/blocked", key: "admin.nav.blocked" },
  { href: "/admin/takedowns", key: "admin.nav.takedowns" },
] as const satisfies readonly { href: string; key: MessageKey }[];

type Access =
  | { state: "checking" }
  | { state: "admin"; adminId: string }
  | { state: "forbidden" }
  | { state: "failed"; failure: Failure };

/**
 * Every /admin page sits in this shell. It asks /auth/admin/check first: a 401 goes to sign-in,
 * a 403 shows "Admins only", and the pages load nothing until the check passes. The Backend
 * checks the role again on every admin call.
 */
export default function AdminShell({ children }: { children: ReactNode }) {
  const api = defaultApi;
  const { t } = useI18n();
  const router = useRouter();
  const pathname = usePathname();
  const [access, setAccess] = useState<Access>({ state: "checking" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api.check(controller.signal).then(
      ({ data, error, response }) => {
        if (controller.signal.aborted) return;
        if (response.status === 401) {
          clearAccessToken();
          router.replace("/auth/sign-in");
          return;
        }
        if (response.status === 403) return setAccess({ state: "forbidden" });
        if (!response.ok || error || !data || data.role !== "admin") {
          return setAccess({ state: "failed", failure: failureOf(response, error) });
        }
        setAccess({ state: "admin", adminId: data.id });
      },
      () => {
        if (!controller.signal.aborted) setAccess({ state: "failed", failure: failureOf(null) });
      },
    );
    return () => controller.abort();
  }, [api, router, attempt]);

  const context = useMemo(
    () => (access.state === "admin" ? { api, adminId: access.adminId } : null),
    [access, api],
  );

  let body: ReactNode;
  if (access.state === "checking") {
    body = <Notice role="status" title={t("admin.checking")} />;
  } else if (access.state === "forbidden") {
    body = (
      <Notice role="alert" title={t("admin.forbidden.title")}>
        <p>{t("admin.forbidden.message")}</p>
        <Link href="/">{t("admin.forbidden.home")}</Link>
      </Notice>
    );
  } else if (access.state === "failed") {
    body = (
      <Notice role="alert" title={t("admin.errors.check")}>
        <p>{t(failureKey(access.failure))}</p>
        <button
          type="button"
          onClick={() => {
            setAccess({ state: "checking" });
            setAttempt((value) => value + 1);
          }}
        >
          {t("admin.retry")}
        </button>
      </Notice>
    );
  } else {
    body = (
      <AdminContext.Provider value={context}>
        <nav className="admin-tabs" aria-label={t("admin.nav.label")}>
          {tabs.map((tab) => (
            <Link
              key={tab.href}
              href={tab.href}
              aria-current={pathname === tab.href ? "page" : undefined}
            >
              {t(tab.key)}
            </Link>
          ))}
        </nav>
        {children}
      </AdminContext.Provider>
    );
  }

  return (
    <main className="my-skills-page">
      <header className="my-skills-topbar">
        <div className="topbar-actions">
          <Link className="my-skills-back" href="/">
            <ArrowLeft size={17} className="flip-rtl" /> {t("admin.home")}
          </Link>
          <LanguageToggle />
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
      <section className="my-skills-content" aria-labelledby="admin-title">
        <div className="my-skills-heading">
          <div>
            <span className="my-skills-eyebrow">
              <ShieldCheck size={15} /> {t("admin.eyebrow")}
            </span>
            <h1 id="admin-title">{t("admin.title")}</h1>
            <p>{t("admin.lead")}</p>
          </div>
        </div>
        {body}
      </section>
    </main>
  );
}
