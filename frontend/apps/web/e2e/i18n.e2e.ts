// P0-i18n browser smoke: English by default; the header toggle switches the whole site to Arabic,
// the choice survives a reload, and the server's first HTML is already Arabic and RTL (no flash).
// Production build, every /api/v1 call mocked in the browser (see playwright.config.ts).
import { expect, test, type Page } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("skillforge-cookie-choice", "rejected");
    window.sessionStorage.setItem("skillforge_access_token", "e2e");
  });
  await page.route(
    (url) => url.pathname === "/api/v1/auth/me",
    (route) => route.fulfill({ status: 401, json: { detail: "Not authenticated" } }),
  );
});

/** <html lang dir> as the server sent it, before any script ran, from the raw HTML. */
async function serverHtml(page: Page, path: string) {
  const response = await page.context().request.get(path);
  const html = await response.text();
  const tag = html.match(/<html[^>]*>/)?.[0] ?? "";
  return {
    lang: tag.match(/\slang="([^"]+)"/)?.[1],
    dir: tag.match(/\sdir="([^"]+)"/)?.[1],
    html,
  };
}

test("English, left to right, by default: in the server HTML and on the page", async ({ page }) => {
  expect(await serverHtml(page, "/")).toMatchObject({ lang: "en", dir: "ltr" });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "What would you like to make?",
  );
  await expect(page).toHaveTitle("SkillForge — Build your AI skills");
  await expect(page.locator("header").getByRole("button", { name: "عربي" })).toBeVisible();
});

test("the toggle switches to Arabic; after a reload the page is still Arabic and RTL, with no flash", async ({
  page,
}) => {
  await page.goto("/skills/new");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("What skill do you need?");
  await page.locator("#skill-description").fill("Review my pull requests");

  await page.getByRole("button", { name: "عربي" }).click();

  // At once, in place: direction, text, and what was typed.
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator("html")).toHaveAttribute("lang", "ar");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("إيه المهارة اللي محتاجها؟");
  await expect(page.locator("#skill-description")).toHaveValue("Review my pull requests");
  await expect(page.locator("main")).toHaveCSS("direction", "rtl");
  const cookie = (await page.context().cookies()).find((c) => c.name === "skillforge-locale");
  expect(cookie).toMatchObject({ value: "ar", path: "/", sameSite: "Lax" });
  expect(cookie!.expires).toBeGreaterThan(Date.now() / 1000 + 300 * 24 * 3600);

  // Every direction and lang the page shows during the reload, from the first parsed <html> on.
  await page.addInitScript(() => {
    const seen: string[] = [];
    (window as unknown as { __seen: string[] }).__seen = seen;
    const record = () => {
      const root = document.documentElement;
      if (root) seen.push(`${root.getAttribute("lang")}/${root.getAttribute("dir")}`);
    };
    record();
    new MutationObserver(record).observe(document, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["lang", "dir"],
    });
  });
  await page.reload();

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("إيه المهارة اللي محتاجها؟");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator("main")).toHaveCSS("direction", "rtl");
  await expect(page.getByRole("button", { name: "EN" })).toBeVisible();
  const seen = await page.evaluate(() => (window as unknown as { __seen: string[] }).__seen);
  // No moment in English or LTR: the server HTML was already Arabic.
  expect(seen.filter((value) => value !== "null/null")).not.toHaveLength(0);
  expect(new Set(seen.filter((value) => value !== "null/null"))).toEqual(new Set(["ar/rtl"]));

  const server = await serverHtml(page, "/skills/new");
  expect(server).toMatchObject({ lang: "ar", dir: "rtl" });
  expect(server.html).toContain("إيه المهارة اللي محتاجها؟");
  await expect(page).toHaveTitle("SkillForge — ابنِ مهاراتك الذكية");
});

test("a server-rendered page (privacy) follows the toggle too, with its title and brand", async ({
  page,
}) => {
  await page.goto("/privacy");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Privacy policy");
  await expect(page).toHaveTitle("Privacy policy draft | SkillForge");

  await page.getByRole("button", { name: "عربي" }).click();

  // The page text comes from the server: the toggle's router refresh renders it again in Arabic.
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("سياسة الخصوصية");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page).toHaveTitle("مسودة سياسة الخصوصية | SkillForge");
  // The brand keeps its period at the end in right-to-left pages.
  await expect(page.locator(".legal-header a").first()).toHaveText("skillforge.");
  const brand = page.locator(".legal-header a span[dir='ltr']");
  await expect(brand).toHaveCSS("direction", "ltr");
  expect((await serverHtml(page, "/privacy")).html).toContain("سياسة الخصوصية");
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("a saved Arabic choice renders Arabic, right to left, from the server alone", async ({
    page,
    context,
    baseURL,
  }) => {
    await context.addCookies([{ name: "skillforge-locale", value: "ar", url: baseURL! }]);
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(page.locator("main")).toHaveCSS("direction", "rtl");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("ما الذي تريد أن تصنعه؟");
  });
});

test("the back arrow points to the inline start in both directions", async ({ page }) => {
  await page.goto("/skills/new");
  const back = page.locator(".skill-create-back svg");
  await expect(back).toHaveCSS("transform", "none");
  await page.getByRole("button", { name: "عربي" }).click();
  // Mirrored in RTL: scaleX(-1).
  await expect(back).toHaveCSS("transform", "matrix(-1, 0, 0, 1, 0, 0)");
});
