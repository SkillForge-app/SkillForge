"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import {
  ArrowUp,
  BookOpen,
  ChevronLeft,
  FilePlus2,
  FolderOpen,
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

const currentUserApi = authApi(createApiClient());

type Message = { role: "user" | "assistant"; text: string };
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

const suggestions = [
  { icon: WandSparkles, title: "Ø¥Ù†Ø´Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø© Ø¬Ø¯ÙŠØ¯Ø©", detail: "Ø§Ø¨Ø¯Ø£ Ù…Ù† ÙÙƒØ±ØªÙƒ" },
  { icon: Search, title: "Ø§ÙƒØªØ´Ø§Ù Ù…Ù‡Ø§Ø±Ø©", detail: "ØªØµÙÙ‘Ø­ Ø§Ù„Ù…ÙƒØªØ¨Ø©" },
  { icon: FilePlus2, title: "ØªØ­Ø³ÙŠÙ† Ù…Ù‡Ø§Ø±Ø©", detail: "Ø·ÙˆÙ‘Ø± Ù…Ø§ Ù„Ø¯ÙŠÙƒ" },
];

const recent = [
  "Ù…Ù‡Ø§Ø±Ø© Ù…Ø±Ø§Ø¬Ø¹Ø© Ø§Ù„ÙƒÙˆØ¯",
  "ÙˆÙƒÙŠÙ„ Ø¯Ø¹Ù… Ø§Ù„Ø¹Ù…Ù„Ø§Ø¡",
  "Ù…Ø³Ø§Ø¹Ø¯ ÙƒØªØ§Ø¨Ø© Ø§Ù„Ù…Ø­ØªÙˆÙ‰",
  "Ø£ØªÙ…ØªØ© ØªÙ‚Ø§Ø±ÙŠØ± Ø£Ø³Ø¨ÙˆØ¹ÙŠØ©",
];

export default function Home() {
  const [displayName, setDisplayName] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const theme = useSyncExternalStore(subscribeToTheme, getThemeSnapshot, getServerThemeSnapshot);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const sidebarRef = useRef<HTMLDivElement>(null);
  const mobileMenuRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!getAccessToken()) return;
    const controller = new AbortController();
    void currentUserApi
      .me(controller.signal)
      .then(({ data, error, response }) => {
        if (controller.signal.aborted) return;
        if (response.status === 401) {
          clearAccessToken();
          return;
        }
        if (response.ok && !error && data?.full_name) setDisplayName(data.full_name);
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

  useEffect(() => {
    let initialTheme: Theme = window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";

    try {
      const savedTheme = window.localStorage.getItem("skillforge-theme");
      if (savedTheme === "light" || savedTheme === "dark") initialTheme = savedTheme;
    } catch {
      // Keep the system preference when browser storage is unavailable.
    }

    applyTheme(initialTheme);
  }, []);

  function toggleTheme() {
    const nextTheme: Theme = theme === "light" ? "dark" : "light";
    applyTheme(nextTheme);

    try {
      window.localStorage.setItem("skillforge-theme", nextTheme);
    } catch {
      // The selected theme remains active for the current page session.
    }
  }

  function startNewChat() {
    setMessages([]);
    setDraft("");
    setSidebarOpen(false);
    inputRef.current?.focus();
  }

  function closeMobileMenu() {
    setSidebarOpen(false);
    queueMicrotask(() => mobileMenuRef.current?.focus());
  }

  function sendMessage(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setMessages((current) => [
      ...current,
      { role: "user", text },
      {
        role: "assistant",
        text: "Ø¬Ù…ÙŠÙ„ØŒ Ø®Ù„Ù‘ÙŠÙ†Ø§ Ù†Ø­ÙˆÙ‘Ù„ ÙÙƒØ±ØªÙƒ Ø¥Ù„Ù‰ Ù…Ù‡Ø§Ø±Ø© ÙˆØ§Ø¶Ø­Ø© ÙˆØ³Ù‡Ù„Ø© Ø§Ù„Ø§Ø³ØªØ®Ø¯Ø§Ù…. Ù…Ø§ Ø§Ù„Ù†ØªÙŠØ¬Ø© Ø§Ù„ØªÙŠ ØªØ±ÙŠØ¯ Ø£Ù† ÙŠØ­ØµÙ„ Ø¹Ù„ÙŠÙ‡Ø§ Ø§Ù„Ù…Ø³ØªØ®Ø¯Ù… ÙÙŠ Ù†Ù‡Ø§ÙŠØ© Ù‡Ø°Ù‡ Ø§Ù„Ù…Ù‡Ø§Ø±Ø©ØŸ",
      },
    ]);
    setDraft("");
  }

  return (
    <main className="app-shell" dir="rtl">
      <a className="skip-link" href="#home">
        Ø§Ù†ØªÙ‚Ù„ Ø¥Ù„Ù‰ Ø§Ù„Ù…Ø­ØªÙˆÙ‰ Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠ
      </a>
      <div
        ref={sidebarRef}
        id="app-sidebar"
        className={`sidebar ${sidebarCollapsed ? "sidebar-collapsed" : ""} ${sidebarOpen ? "sidebar-mobile-open" : ""}`}
        aria-label="Ø§Ù„Ù‚Ø§Ø¦Ù…Ø© Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©"
        role={sidebarOpen ? "dialog" : "complementary"}
        aria-modal={sidebarOpen || undefined}
      >
        <div className="sidebar-top">
          <a
            className="brand"
            href="#home"
            onClick={startNewChat}
            aria-label="SkillForge â€” Ø§Ù„Ø±Ø¦ÙŠØ³ÙŠØ©"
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
            aria-label={sidebarCollapsed ? "ØªÙˆØ³ÙŠØ¹ Ø§Ù„Ù‚Ø§Ø¦Ù…Ø©" : "Ø·ÙŠ Ø§Ù„Ù‚Ø§Ø¦Ù…Ø©"}
            aria-expanded={!sidebarCollapsed}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <button
            className="icon-button mobile-close"
            onClick={closeMobileMenu}
            aria-label="Ø¥ØºÙ„Ø§Ù‚ Ø§Ù„Ù‚Ø§Ø¦Ù…Ø©"
          >
            <X size={19} />
          </button>
        </div>

        <Link className="new-skill-button" href="/skills/new">
          <Plus size={17} strokeWidth={1.8} />
          <span>Ø¥Ù†Ø´Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø©</span>
        </Link>

        <nav className="primary-nav" id="primary-navigation" aria-label="Ø§Ù„ØªÙ†Ù‚Ù„">
          <Link className="nav-item" href="/skills/new">
            <WandSparkles size={17} />
            <span>Ø¥Ù†Ø´Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø©</span>
          </Link>
          <Link className="nav-item" href="/my/skills">
            <FolderOpen size={17} />
            <span>Ù…Ù‡Ø§Ø±Ø§ØªÙŠ</span>
          </Link>
          <Link className="nav-item" href="/library">
            <BookOpen size={17} />
            <span>Ù…ÙƒØªØ¨Ø© Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª</span>
          </Link>
        </nav>

        <div className="history-section">
          <div className="section-label">
            <span>Ø£Ø­Ø¯Ø« Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª</span>
          </div>
          {recent.map((item, index) => (
            <div className={`history-item ${index === 0 ? "history-current" : ""}`} key={item}>
              <span className="history-dot" />
              <span>{item}</span>
            </div>
          ))}
        </div>

        <div className="sidebar-bottom">
          <Link className="profile-button" href="/auth/sign-in">
            <span className="avatar">Ø¯</span>
            <span className="profile-copy">
              <strong>ØªØ³Ø¬ÙŠÙ„ Ø§Ù„Ø¯Ø®ÙˆÙ„</strong>
              <small>Ø­Ø³Ø§Ø¨Ùƒ Ø§Ù„Ø´Ø®ØµÙŠ</small>
            </span>
          </Link>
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
              aria-label="ÙØªØ­ Ø§Ù„Ù‚Ø§Ø¦Ù…Ø©"
              aria-controls="app-sidebar"
              aria-expanded={sidebarOpen}
            >
              <Menu size={20} />
            </button>
            <span className="workspace-label">Ù…Ø³Ø§Ø­Ø© Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª</span>
          </div>
          <div className="topbar-end">
            <button
              className="icon-button theme-toggle"
              onClick={toggleTheme}
              aria-label={theme === "light" ? "ØªÙØ¹ÙŠÙ„ Ø§Ù„ÙˆØ¶Ø¹ Ø§Ù„Ø¯Ø§ÙƒÙ†" : "ØªÙØ¹ÙŠÙ„ Ø§Ù„ÙˆØ¶Ø¹ Ø§Ù„ÙØ§ØªØ­"}
              aria-pressed={theme === "dark"}
              title={theme === "light" ? "Ø§Ù„ÙˆØ¶Ø¹ Ø§Ù„Ø¯Ø§ÙƒÙ†" : "Ø§Ù„ÙˆØ¶Ø¹ Ø§Ù„ÙØ§ØªØ­"}
            >
              {theme === "light" ? <Moon size={18} /> : <Sun size={18} />}
            </button>
          </div>
        </header>

        {messages.length === 0 ? (
          <div className="welcome-view">
            <div className="welcome-content">
              <div className="welcome-symbol">
                <Sparkles size={23} strokeWidth={1.5} />
              </div>
              <h1>
                Ø£Ù‡Ù„Ù‹Ø§ {displayName || "Ø¨Ùƒ"}ØŒ
                <br />
                <span>Ù…Ø§ Ø§Ù„Ø°ÙŠ ØªØ±ÙŠØ¯ Ø£Ù† ØªØµÙ†Ø¹Ù‡ØŸ</span>
              </h1>
              <p className="welcome-description">Ø­ÙˆÙ‘Ù„ Ø£ÙÙƒØ§Ø±Ùƒ Ø¥Ù„Ù‰ Ù…Ù‡Ø§Ø±Ø§Øª Ø°ÙƒÙŠØ©ØŒ Ø®Ø·ÙˆØ© Ø¨Ø®Ø·ÙˆØ©.</p>

              <form className="composer" onSubmit={sendMessage}>
                <label className="sr-only" htmlFor="prompt">
                  Ø§ÙƒØªØ¨ ÙÙƒØ±ØªÙƒ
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
                  placeholder="ØµÙ Ø§Ù„Ù…Ù‡Ø§Ø±Ø© Ø§Ù„ØªÙŠ ØªØ±ÙŠØ¯ Ø¥Ù†Ø´Ø§Ø¡Ù‡Ø§..."
                  rows={2}
                />
                <div className="composer-footer">
                  <div className="composer-tools">
                    <button type="button" className="composer-tool" aria-label="Ø¥Ø¶Ø§ÙØ© Ø³ÙŠØ§Ù‚">
                      <Plus size={17} />
                    </button>
                    <span className="composer-hint">Ø§ÙƒØªØ¨ ÙÙƒØ±ØªÙƒ Ø¨Ø·Ø±ÙŠÙ‚ØªÙƒ</span>
                  </div>
                  <button
                    className={`send-button ${draft.trim() ? "send-ready" : ""}`}
                    type="submit"
                    disabled={!draft.trim()}
                    aria-label="Ø¥Ø±Ø³Ø§Ù„ Ø§Ù„Ø±Ø³Ø§Ù„Ø©"
                  >
                    <ArrowUp size={19} />
                  </button>
                </div>
              </form>
              <div className="suggestion-grid">
                {suggestions.map(({ icon: Icon, title, detail }) => (
                  <button
                    className="suggestion"
                    key={title}
                    onClick={() => {
                      setDraft(
                        title === "Ø¥Ù†Ø´Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø© Ø¬Ø¯ÙŠØ¯Ø©"
                          ? "Ø£Ø±ÙŠØ¯ Ø¥Ù†Ø´Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø© Ø¬Ø¯ÙŠØ¯Ø© ØªØ³Ø§Ø¹Ø¯Ù†ÙŠ Ø¹Ù„Ù‰ "
                          : title === "Ø§ÙƒØªØ´Ø§Ù Ù…Ù‡Ø§Ø±Ø©"
                            ? "Ø£Ø¨Ø­Ø« Ø¹Ù† Ù…Ù‡Ø§Ø±Ø© ØªØ³Ø§Ø¹Ø¯Ù†ÙŠ Ø¹Ù„Ù‰ "
                            : "Ø£Ø±ÙŠØ¯ ØªØ­Ø³ÙŠÙ† Ù…Ù‡Ø§Ø±ØªÙŠ ÙÙŠ ",
                      );
                      inputRef.current?.focus();
                    }}
                  >
                    <span className="suggestion-icon">
                      <Icon size={17} strokeWidth={1.7} />
                    </span>
                    <span className="suggestion-copy">
                      <strong>{title}</strong>
                      <small>{detail}</small>
                    </span>
                    <ChevronLeft className="suggestion-arrow" size={15} />
                  </button>
                ))}
              </div>
              <p className="privacy-note">
                <span className="privacy-dot" /> Ù…Ø³Ø§Ø­ØªÙƒ Ø®Ø§ØµØ©. Ù…Ù‡Ø§Ø±Ø§ØªÙƒ ØªØ¨Ù‚Ù‰ Ù…Ù„ÙƒÙƒ.
              </p>
            </div>
            <div className="welcome-footer">
              <span>SkillForge ÙŠØ³Ø§Ø¹Ø¯Ùƒ Ø¹Ù„Ù‰ Ø¨Ù†Ø§Ø¡ Ù…Ù‡Ø§Ø±Ø§ØªÙƒ Ø§Ù„Ø°ÙƒÙŠØ©</span>
              <button>Ø­ÙˆÙ„ SkillForge</button>
            </div>
          </div>
        ) : (
          <div className="conversation-view">
            <div className="conversation-messages" aria-live="polite">
              {messages.map((message, index) => (
                <article
                  className={`message message-${message.role}`}
                  key={`${index}-${message.role}`}
                >
                  {message.role === "assistant" && (
                    <span className="message-mark">
                      <Sparkles size={15} />
                    </span>
                  )}
                  <p>{message.text}</p>
                </article>
              ))}
            </div>
            <form className="composer conversation-composer" onSubmit={sendMessage}>
              <label className="sr-only" htmlFor="reply">
                Ø§ÙƒØªØ¨ Ø±Ø¯Ùƒ
              </label>
              <textarea
                id="reply"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    sendMessage();
                  }
                }}
                placeholder="Ø§ÙƒØªØ¨ Ø±Ø¯Ùƒ..."
                rows={2}
              />
              <div className="composer-footer">
                <div className="composer-tools">
                  <button type="button" className="composer-tool" aria-label="Ø¥Ø¶Ø§ÙØ© Ø³ÙŠØ§Ù‚">
                    <Plus size={17} />
                  </button>
                </div>
                <button
                  className={`send-button ${draft.trim() ? "send-ready" : ""}`}
                  type="submit"
                  disabled={!draft.trim()}
                  aria-label="Ø¥Ø±Ø³Ø§Ù„ Ø§Ù„Ø±Ø³Ø§Ù„Ø©"
                >
                  <ArrowUp size={19} />
                </button>
              </div>
            </form>
            <p className="conversation-note">Ù‚Ø¯ ØªØ­ØªØ§Ø¬ Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª Ø§Ù„Ù…Ù†Ø´Ø£Ø© Ø¥Ù„Ù‰ Ù…Ø±Ø§Ø¬Ø¹Ø© Ù‚Ø¨Ù„ Ø§Ø³ØªØ®Ø¯Ø§Ù…Ù‡Ø§.</p>
          </div>
        )}
      </section>
    </main>
  );
}

