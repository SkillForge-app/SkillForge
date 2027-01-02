// P0-7 browser smoke: the home composer hands its text to /skills/new without the URL.
import { expect, test } from "@playwright/test";
import { setLocaleCookie } from "./locale";

// P0-i18n: these checks read the Arabic text, so they run with the Arabic locale cookie.
test.beforeEach(async ({ context, baseURL }) => {
  await setLocaleCookie(context, baseURL, "ar");
});

const request = "عايز مساعد يراجع عقود السرية ويشرح البنود الخطيرة";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("skillforge-cookie-choice", "rejected");
    window.sessionStorage.setItem("skillforge_access_token", "e2e");
  });
  // The home page asks who is signed in; no Backend here.
  await page.route(
    (url) => url.pathname === "/api/v1/auth/me",
    (route) =>
      route.fulfill({ json: { id: "user-e2e", email: "e2e@example.test", full_name: "E2E" } }),
  );
});

test("the composer opens /skills/new pre-filled, with no request text in the URL", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("اكتب فكرتك").fill(request);
  await page.getByRole("button", { name: "متابعة لإنشاء المهارة" }).click();

  await expect(page).toHaveURL(/\/skills\/new$/);
  expect(new URL(page.url()).search).toBe("");
  const description = page.getByLabel(/احكي لنا عن الدور أو المهمة/);
  await expect(description).toHaveValue(request);
  expect(
    await page.evaluate(() => window.sessionStorage.getItem("skillforge_draft_request")),
  ).toBeNull();

  await page.reload();
  await expect(description).toHaveValue("");
});
