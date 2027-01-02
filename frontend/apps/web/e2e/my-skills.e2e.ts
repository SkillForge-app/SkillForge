// P0-4 / P0-5 browser smoke: My Skills keeps the chosen theme on a hard load and lists wizard work.
// Production build, every /api/v1 call mocked in the browser (see playwright.config.ts).
import { expect, test, type Page } from "@playwright/test";
import { setLocaleCookie } from "./locale";

// P0-i18n: these checks read the Arabic text, so they run with the Arabic locale cookie.
test.beforeEach(async ({ context, baseURL }) => {
  await setLocaleCookie(context, baseURL, "ar");
});

const darkCanvas = "rgb(28, 27, 25)"; // --background of .dark
const now = "2026-12-20T00:00:00Z";

async function mockApi(page: Page) {
  const responses: Record<string, unknown> = {
    "/api/v1/projects": [
      { id: "p1", name: "Code reviewer", description: null, created_at: now, updated_at: now },
    ],
    "/api/v1/projects/p1/design-runs": [
      { id: "run-e2e", status: "needs_input", questions: [], created_at: now, updated_at: now },
    ],
    "/api/v1/registry/skills/mine": [],
    "/api/v1/auth/me": { full_name: "E2E" },
  };
  await page.route(
    (url) => url.pathname in responses,
    (route) => route.fulfill({ json: responses[new URL(route.request().url()).pathname] }),
  );
}

test.use({ colorScheme: "light" });

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("skillforge-cookie-choice", "rejected");
    window.sessionStorage.setItem("skillforge_access_token", "e2e");
  });
  await mockApi(page);
});

test("a dark theme picked on the home page survives a hard reload of My Skills", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "تفعيل الوضع الداكن" }).click();
  await page.goto("/my/skills");
  await page.reload();

  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("main")).toHaveCSS("background-color", darkCanvas);
  await expect(page.getByRole("heading", { level: 3, name: "Code reviewer" })).toBeVisible();
  await expect(page.getByRole("link", { name: "جاوب على الأسئلة" })).toHaveAttribute(
    "href",
    "/skills/requests/run-e2e/questions",
  );
});

test("the saved theme is applied before any of the app's JavaScript", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("skillforge-theme", "dark"));
  await page.route("**/_next/static/**/*.js", (route) => route.abort());
  await page.goto("/my/skills");

  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("main")).toHaveCSS("background-color", darkCanvas);
});
