"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowUp,
  BookOpen,
  ChevronRight,
  FilePlus2,
  FolderOpen,
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
  Sun,
  UserRound,
  WandSparkles,
  X,
} from "lucide-react";
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { authApi } from "@/lib/api/auth";
import { saveDraftRequest } from "@/lib/skill-session";
import LanguageToggle from "@/components/language-toggle";
import { themeStorageKey } from "@/components/theme-script";
import { useI18n } from "@/lib/i18n/client";

const currentUserApi = authApi(createApiClient());

type Theme = "light" | "dark";

const themeSubscribers = new Set<() => void>();

function subscribeToTheme(subscriber: () => void) {
  themeSubscribers.add(subscriber);
  return () => {
    themeSubscribers.delete(subscriber);
  };
}

function getThemeSnapshot(): Theme {
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

function getServerThemeSnapshot(): Theme {
  return "light";
}

function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.classList.toggle("dark", theme === "dark");
  themeSubscribers.forEach((subscriber) => subscriber());
}

// "Create" starts the composer's text; the other two open the pages they name.
const suggestions = [
  { id: "create", icon: WandSparkles, href: null },
  { id: "discover", icon: Search, href: "/library" },
  { id: "improve", icon: FilePlus2, href: "/my/skills" },
] as const;

export default function Home() {
  const router = useRouter();
  const { t } = useI18n();
  const [displayName, setDisplayName] = useState("");
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  // Only shows the Admin link; /admin checks /auth/admin/check and the Backend checks every call.
  const [isAdmin, setIsAdmin] = useState(false);
  const [draft, setDraft] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const theme = useSyncExternalStore(subscribeToTheme, getThemeSnapshot, getServerThemeSnapshot);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const sidebarRef = useRef<HTMLDivElement>(null);
  const mobileMenuRef = useRef<HTMLButtonElement>(null);

  function handleLogout() {
    clearAccessToken();
    setIsAuthenticated(false);
    setIsAdmin(false);
    setDisplayName("");
    router.push("/auth/sign-in");
  }

  useEffect(() => {
    if (!getAccessToken()) return;
    const controller = new AbortController();
    void currentUserApi
      .me(controller.signal)
      .then(({ data, error, response }) => {
        if (controller.signal.aborted) return;
        if (response.status === 401) {
          clearAccessToken();
          setIsAuthenticated(false);
          return;
        }
        if (!response.ok || error) return;
        setIsAuthenticated(true);
        setIsAdmin(data?.role === "admin");
        if (data?.full_name) setDisplayName(data.full_name);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!sidebarOpen) return;

    const sidebar = sidebarRef.current;
    if (!sidebar) return;

    const getFocusableElements = () =>
      Array.from(
        sidebar.querySelectorAll<HTMLElement>(
          "a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled])",
        ),
      ).filter((element) => getComputedStyle(element).display !== "none");

    const focusableElements = getFocusableElements();
    focusableElements[0]?.focus();

    function handleDrawerKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        setSidebarOpen(false);
        queueMicrotask(() => mobileMenuRef.current?.focus());
        return;
      }

      if (event.key !== "Tab") return;
      const currentFocusableElements = getFocusableElements();
      if (!currentFocusableElements.length) return;

      const first = currentFocusableElements[0];
      const last = currentFocusableElements[currentFocusableElements.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", handleDrawerKeyDown);
    return () => document.removeEventListener("keydown", handleDrawerKeyDown);
  }, [sidebarOpen]);

  function toggleTheme() {
    const nextTheme: Theme = theme === "light" ? "dark" : "light";
    applyTheme(nextTheme);

    try {
      window.localStorage.setItem(themeStorageKey, nextTheme);
    } catch {
      // The selected theme remains active for the current page session.
    }
  }

  function startNewChat() {
    setDraft("");
    setSidebarOpen(false);
    inputRef.current?.focus();
  }

  function closeMobileMenu() {
    setSidebarOpen(false);
    queueMicrotask(() => mobileMenuRef.current?.focus());
  }

  // No canned chat (P0-7): the text goes to /skills/new through sessionStorage, never the URL.
  function sendMessage(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const request = draft.trim();
    if (!request) return;
    // Without storage the new-skill page opens empty; the request never goes into the URL.
    saveDraftRequest(request);
    router.push("/skills/new");
  }

  return (
    <main className="app-shell">
      <a className="skip-link" href="#home">
        {t("home.skipLink")}
      </a>
      <div
        ref={sidebarRef}
        id="app-sidebar"
        className={`sidebar ${sidebarCollapsed ? "sidebar-collapsed" : ""} ${sidebarOpen ? "sidebar-mobile-open" : ""}`}
        aria-label={t("home.sidebar")}
        role={sidebarOpen ? "dialog" : "complementary"}
        aria-modal={sidebarOpen || undefined}
      >
        <div className="sidebar-top">
          <a
            className="brand"
            href="#home"
            onClick={startNewChat}
            aria-label={t("common.homeLabel")}
          >
            <span className="brand-mark">
              <Sparkles size={18} strokeWidth={1.8} />
            </span>
            <span className="brand-name">
              skillforge<span className="brand-period">.</span>
            </span>
          </a>
          <button
            className="icon-button sidebar-toggle"
            onClick={() => setSidebarCollapsed((value) => !value)}
            aria-label={sidebarCollapsed ? t("home.expandSidebar") : t("home.collapseSidebar")}
            aria-expanded={!sidebarCollapsed}
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen size={18} className="flip-rtl" />
            ) : (
              <PanelLeftClose size={18} className="flip-rtl" />
            )}
          </button>
          <button
            className="icon-button mobile-close"
            onClick={closeMobileMenu}
            aria-label={t("home.closeMenu")}
          >
            <X size={19} />
          </button>
        </div>

        <Link className="new-skill-button" href="/skills/new">
          <Plus size={17} strokeWidth={1.8} />
          <span>{t("home.newSkill")}</span>
        </Link>

        <nav className="primary-nav" id="primary-navigation" aria-label={t("home.navigation")}>
          <Link className="nav-item" href="/skills/new">
            <WandSparkles size={17} />
            <span>{t("home.newSkill")}</span>
          </Link>
          <Link className="nav-item" href="/my/skills">
            <FolderOpen size={17} />
            <span>{t("home.mySkills")}</span>
          </Link>
          <Link className="nav-item" href="/library">
            <BookOpen size={17} />
            <span>{t("home.library")}</span>
          </Link>
          {isAdmin && (
            <Link className="nav-item" href="/admin">
              <ShieldCheck size={17} />
              <span>{t("home.admin")}</span>
            </Link>
          )}
        </nav>

        <div className="sidebar-bottom">
          {isAuthenticated ? (
            <div className="sidebar-authenticated-profile">
              <Link className="profile-button" href="/my/skills">
                <span className="avatar">{displayName?.[0] ?? t("home.avatarFallback")}</span>
                <span className="profile-copy">
                  <strong>{displayName || t("home.account")}</strong>
                  <small>{t("home.mySkills")}</small>
                </span>
              </Link>
              <button className="profile-button" type="button" onClick={handleLogout}>
                <LogOut size={17} />
                <span className="profile-copy">
                  <strong>{t("home.signOut")}</strong>
                </span>
              </button>
            </div>
          ) : (
            <Link className="profile-button" href="/auth/sign-in">
              <span className="avatar">{t("home.signedOutAvatar")}</span>
              <span className="profile-copy">
                <strong>{t("home.signIn")}</strong>
                <small>{t("home.personalAccount")}</small>
              </span>
            </Link>
          )}
        </div>
      </div>

      {sidebarOpen && (
        <button
          className="mobile-scrim"
          onClick={closeMobileMenu}
          aria-hidden="true"
          tabIndex={-1}
        />
      )}

      <section className="workspace" id="home" tabIndex={-1} aria-hidden={sidebarOpen}>
        <header className="topbar">
          <div className="topbar-start">
            <button
              ref={mobileMenuRef}
              className="icon-button mobile-menu"
              onClick={() => setSidebarOpen(true)}
              aria-label={t("home.openMenu")}
              aria-controls="app-sidebar"
              aria-expanded={sidebarOpen}
            >
              <Menu size={20} />
            </button>
            <span className="workspace-label">{t("home.workspace")}</span>
          </div>
          <div className="topbar-end">
            <LanguageToggle />
            {isAuthenticated && (
              <Link
                className="icon-button"
                href="/account"
                aria-label={t("home.accountSettings")}
                title={t("home.accountSettings")}
              >
                <UserRound size={18} aria-hidden="true" />
              </Link>
            )}
            <button
              className="icon-button theme-toggle"
              onClick={toggleTheme}
              aria-label={theme === "light" ? t("home.darkOn") : t("home.lightOn")}
              aria-pressed={theme === "dark"}
              title={theme === "light" ? t("home.darkTitle") : t("home.lightTitle")}
            >
              {theme === "light" ? <Moon size={18} /> : <Sun size={18} />}
            </button>
          </div>
        </header>

        <div className="welcome-view">
          <div className="welcome-content">
            <div className="welcome-symbol">
              <Sparkles size={23} strokeWidth={1.5} />
            </div>
            <h1>
              {displayName
                ? t("home.greetingNamed", { name: displayName })
                : t("home.greetingAnonymous")}
              <br />
              <span>{t("home.question")}</span>
            </h1>
            <p className="welcome-description">{t("home.description")}</p>

            <form className="composer" onSubmit={sendMessage}>
              <label className="sr-only" htmlFor="prompt">
                {t("home.promptLabel")}
              </label>
              <textarea
                id="prompt"
                ref={inputRef}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    sendMessage();
                  }
                }}
                placeholder={t("home.promptPlaceholder")}
                maxLength={3900}
                rows={2}
              />
              <div className="composer-footer">
                <div className="composer-tools">
                  <span className="composer-hint">{t("home.promptHint")}</span>
                </div>
                <button
                  className={`send-button ${draft.trim() ? "send-ready" : ""}`}
                  type="submit"
                  disabled={!draft.trim()}
                  aria-label={t("home.send")}
                >
                  <ArrowUp size={19} />
                </button>
              </div>
            </form>
            <div className="suggestion-grid">
              {suggestions.map(({ id, icon: Icon, href }) => {
                const content = (
                  <>
                    <span className="suggestion-icon">
                      <Icon size={17} strokeWidth={1.7} />
                    </span>
                    <span className="suggestion-copy">
                      <strong>{t(`home.suggestions.${id}.title`)}</strong>
                      <small>{t(`home.suggestions.${id}.detail`)}</small>
                    </span>
                    <ChevronRight className="suggestion-arrow flip-rtl" size={15} />
                  </>
                );
                return href ? (
                  <Link className="suggestion" key={id} href={href}>
                    {content}
                  </Link>
                ) : (
                  <button
                    className="suggestion"
                    key={id}
                    type="button"
                    onClick={() => {
                      setDraft(t("home.createStarter"));
                      inputRef.current?.focus();
                    }}
                  >
                    {content}
                  </button>
                );
              })}
            </div>
            <p className="privacy-note">
              <span className="privacy-dot" /> {t("home.privacy")}
            </p>
          </div>
          <div className="welcome-footer">
            <span>{t("home.footer")}</span>
          </div>
        </div>
      </section>
    </main>
  );
}
