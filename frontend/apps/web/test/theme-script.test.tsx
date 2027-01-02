import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, render, screen } from "./render";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The home page routes its composer with the App Router.
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

import Home from "@/app/page";
import RootDocument from "@/components/root-document";
import { themeScript, themeStorageKey } from "@/components/theme-script";

const html = document.documentElement;
const originalMatchMedia = window.matchMedia;

/** Run the script the way the browser does while it parses <head>. */
const runThemeScript = () => new Function(themeScript)();

function systemPrefersDark(dark: boolean) {
  window.matchMedia = vi.fn().mockReturnValue({ matches: dark }) as typeof window.matchMedia;
}

function expectTheme(theme: "light" | "dark") {
  expect(html.getAttribute("data-theme")).toBe(theme);
  expect(html.classList.contains("dark")).toBe(theme === "dark");
}

describe("theme script", () => {
  beforeEach(() => {
    window.localStorage.clear();
    html.removeAttribute("data-theme");
    html.classList.remove("dark");
    systemPrefersDark(false);
  });
  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    vi.restoreAllMocks();
  });

  it.each([
    ["dark", false],
    ["light", true],
  ] as const)("uses the saved %s theme over the system one", (saved, systemDark) => {
    window.localStorage.setItem(themeStorageKey, saved);
    systemPrefersDark(systemDark);
    runThemeScript();
    expectTheme(saved);
  });

  it.each([
    [true, "dark"],
    [false, "light"],
  ] as const)("follows the system when nothing is saved (dark: %s)", (systemDark, theme) => {
    systemPrefersDark(systemDark);
    runThemeScript();
    expectTheme(theme);
    expect(window.localStorage.getItem(themeStorageKey)).toBeNull();
  });

  it("ignores a saved value it does not know", () => {
    window.localStorage.setItem(themeStorageKey, "sepia");
    systemPrefersDark(true);
    runThemeScript();
    expectTheme("dark");
  });

  it("follows the system when storage is blocked", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    systemPrefersDark(true);
    runThemeScript();
    expectTheme("dark");
  });

  it("is in the <head> of every page, ahead of the content", () => {
    const markup = renderToStaticMarkup(
      <RootDocument locale="en">
        <p>content</p>
      </RootDocument>,
    );
    const script = markup.indexOf(themeStorageKey);
    expect(script).toBeGreaterThan(markup.indexOf("<head>"));
    expect(script).toBeLessThan(markup.indexOf("</head>"));
  });

  it("is what the home page toggle starts from and saves to", () => {
    window.localStorage.setItem(themeStorageKey, "dark");
    runThemeScript();
    render(<Home />);

    fireEvent.click(screen.getByRole("button", { name: "تفعيل الوضع الفاتح" }));

    expectTheme("light");
    expect(window.localStorage.getItem(themeStorageKey)).toBe("light");
  });
});

describe("My Skills and skill detail styles", () => {
  it("take every colour from the shared tokens", () => {
    const css = readFileSync(resolve(__dirname, "../app/globals.css"), "utf8");
    const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(([, selector]) =>
      /\.(my-skills|skill-detail)-/.test(selector!),
    );
    expect(rules.length).toBeGreaterThan(50);
    const hardCoded = rules
      .filter(([, , body]) => /#[0-9a-f]{3,8}\b|\b(rgb|hsl)a?\(/i.test(body!))
      .map(([, selector]) => selector!.trim());
    expect(hardCoded).toEqual([]);
  });
});
