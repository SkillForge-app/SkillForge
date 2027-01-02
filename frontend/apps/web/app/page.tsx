"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowUp,
  BookOpen,
  ChevronLeft,
  FilePlus2,
  FolderOpen,
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Sparkles,
  Sun,
  WandSparkles,
  X,
} from "lucide-react";
import { clearAccessToken, createApiClient, getAccessToken } from "@/lib/api/client";
import { authApi } from "@/lib/api/auth";
import { saveDraftRequest } from "@/lib/skill-session";
import { themeStorageKey } from "@/components/theme-script";

const currentUserApi = authApi(createApiClient());

type Theme = "light" | "dark";

// Every user-facing string of this page, so it can move to an en/ar file later.
const text = {
  skipLink: "انتقل إلى المحتوى الرئيسي",
  sidebar: "القائمة الرئيسية",
  home: "SkillForge — الرئيسية",
  expandSidebar: "توسيع القائمة",
  collapseSidebar: "طي القائمة",
  closeMenu: "إغلاق القائمة",
  openMenu: "فتح القائمة",
  newSkill: "إنشاء مهارة",
  navigation: "التنقل",
  mySkills: "مهاراتي",
  library: "مكتبة المهارات",
  account: "حسابك",
  signOut: "تسجيل الخروج",
  signIn: "تسجيل الدخول",
  personalAccount: "حسابك الشخصي",
  avatarFallback: "ع",
  signedOutAvatar: "د",
  workspace: "مساحة المهارات",
  darkOn: "تفعيل الوضع الداكن",
  lightOn: "تفعيل الوضع الفاتح",
  darkTitle: "الوضع الداكن",
  lightTitle: "الوضع الفاتح",
  greeting: (name: string) => `أهلًا ${name || "بك"}،`,
  question: "ما الذي تريد أن تصنعه؟",
  description: "حوّل أفكارك إلى مهارات ذكية، خطوة بخطوة.",
  promptLabel: "اكتب فكرتك",
  promptPlaceholder: "صف المهارة التي تريد إنشاءها...",
  promptHint: "هنكمّل في صفحة إنشاء المهارة",
  send: "متابعة لإنشاء المهارة",
  createStarter: "أريد إنشاء مهارة جديدة تساعدني على ",
  suggestions: {
    create: { title: "إنشاء مهارة جديدة", detail: "ابدأ من فكرتك" },
    discover: { title: "اكتشاف مهارة", detail: "تصفّح المكتبة" },
    improve: { title: "تحسين مهارة", detail: "طوّر ما لديك" },
  },
  privacy: "مساحتك خاصة. مهاراتك تبقى ملكك.",
  footer: "SkillForge يساعدك على بناء مهاراتك الذكية",
};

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
  const [displayName, setDisplayName] = useState("");
  const [isAuthenticated, setIsAuthenticated] = useState(false);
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
    <main className="app-shell" dir="rtl">
      <a className="skip-link" href="#home">
        {text.skipLink}
      </a>
      <div
        ref={sidebarRef}
        id="app-sidebar"
        className={`sidebar ${sidebarCollapsed ? "sidebar-collapsed" : ""} ${sidebarOpen ? "sidebar-mobile-open" : ""}`}
        aria-label={text.sidebar}
        role={sidebarOpen ? "dialog" : "complementary"}
        aria-modal={sidebarOpen || undefined}
      >
        <div className="sidebar-top">
          <a className="brand" href="#home" onClick={startNewChat} aria-label={text.home}>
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
            aria-label={sidebarCollapsed ? text.expandSidebar : text.collapseSidebar}
            aria-expanded={!sidebarCollapsed}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <button
            className="icon-button mobile-close"
            onClick={closeMobileMenu}
            aria-label={text.closeMenu}
          >
            <X size={19} />
          </button>
        </div>

        <Link className="new-skill-button" href="/skills/new">
          <Plus size={17} strokeWidth={1.8} />
          <span>{text.newSkill}</span>
        </Link>

        <nav className="primary-nav" id="primary-navigation" aria-label={text.navigation}>
          <Link className="nav-item" href="/skills/new">
            <WandSparkles size={17} />
            <span>{text.newSkill}</span>
          </Link>
          <Link className="nav-item" href="/my/skills">
            <FolderOpen size={17} />
            <span>{text.mySkills}</span>
          </Link>
          <Link className="nav-item" href="/library">
            <BookOpen size={17} />
            <span>{text.library}</span>
          </Link>
        </nav>

        <div className="sidebar-bottom">
          {isAuthenticated ? (
            <div className="sidebar-authenticated-profile">
              <Link className="profile-button" href="/my/skills">
                <span className="avatar">{displayName?.[0] ?? text.avatarFallback}</span>
                <span className="profile-copy">
                  <strong>{displayName || text.account}</strong>
                  <small>{text.mySkills}</small>
                </span>
              </Link>
              <button className="profile-button" type="button" onClick={handleLogout}>
                <LogOut size={17} />
                <span className="profile-copy">
                  <strong>{text.signOut}</strong>
                </span>
              </button>
            </div>
          ) : (
            <Link className="profile-button" href="/auth/sign-in">
              <span className="avatar">{text.signedOutAvatar}</span>
              <span className="profile-copy">
                <strong>{text.signIn}</strong>
                <small>{text.personalAccount}</small>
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
              aria-label={text.openMenu}
              aria-controls="app-sidebar"
              aria-expanded={sidebarOpen}
            >
              <Menu size={20} />
            </button>
            <span className="workspace-label">{text.workspace}</span>
          </div>
          <div className="topbar-end">
            <button
              className="icon-button theme-toggle"
              onClick={toggleTheme}
              aria-label={theme === "light" ? text.darkOn : text.lightOn}
              aria-pressed={theme === "dark"}
              title={theme === "light" ? text.darkTitle : text.lightTitle}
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
              {text.greeting(displayName)}
              <br />
              <span>{text.question}</span>
            </h1>
            <p className="welcome-description">{text.description}</p>

            <form className="composer" onSubmit={sendMessage}>
              <label className="sr-only" htmlFor="prompt">
                {text.promptLabel}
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
                placeholder={text.promptPlaceholder}
                maxLength={3900}
                rows={2}
              />
              <div className="composer-footer">
                <div className="composer-tools">
                  <span className="composer-hint">{text.promptHint}</span>
                </div>
                <button
                  className={`send-button ${draft.trim() ? "send-ready" : ""}`}
                  type="submit"
                  disabled={!draft.trim()}
                  aria-label={text.send}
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
                      <strong>{text.suggestions[id].title}</strong>
                      <small>{text.suggestions[id].detail}</small>
                    </span>
                    <ChevronLeft className="suggestion-arrow" size={15} />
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
                      setDraft(text.createStarter);
                      inputRef.current?.focus();
                    }}
                  >
                    {content}
                  </button>
                );
              })}
            </div>
            <p className="privacy-note">
              <span className="privacy-dot" /> {text.privacy}
            </p>
          </div>
          <div className="welcome-footer">
            <span>{text.footer}</span>
          </div>
        </div>
      </section>
    </main>
  );
}
