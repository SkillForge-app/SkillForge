// P2-1 browser smoke: /admin on the production build, every /api/v1 call mocked in the browser.
import { expect, test, type Page } from "@playwright/test";
import { setLocaleCookie } from "./locale";

const now = "2026-12-20T00:00:00Z";
const adminId = "aaaaaaaa-0000-4000-8000-000000000001";

async function mockApi(page: Page, checkStatus: number) {
  const responses: Record<string, { status?: number; json: unknown }> = {
    "/api/v1/auth/admin/check": {
      status: checkStatus,
      json:
        checkStatus === 200
          ? {
              id: adminId,
              email: "admin@example.com",
              full_name: "Admin",
              role: "admin",
              is_active: true,
              created_at: now,
            }
          : { detail: "Admin access required" },
    },
    "/api/v1/admin/users": {
      json: {
        items: [
          {
            id: adminId,
            email: "admin@example.com",
            role: "admin",
            is_active: true,
            created_at: now,
            project_count: 0,
          },
          {
            id: "u-mona",
            email: "mona@example.com",
            role: "user",
            is_active: true,
            created_at: now,
            project_count: 2,
          },
        ],
        total: 2,
        limit: 20,
        offset: 0,
      },
    },
    "/api/v1/admin/takedowns": {
      json: {
        items: [
          {
            id: "t1",
            skill_id: "5ca1ab1e-0000-4000-8000-000000000000",
            skill_name: "Scraper",
            admin_id: adminId,
            admin_email: "admin@example.com",
            reason: "Copied from a paid course",
            created_at: now,
          },
        ],
        total: 1,
        limit: 20,
        offset: 0,
      },
    },
  };
  await page.route(
    (url) => url.pathname in responses,
    (route) => {
      const answer = responses[new URL(route.request().url()).pathname];
      return route.fulfill({ status: answer.status ?? 200, json: answer.json });
    },
  );
}

test.beforeEach(async ({ context, baseURL, page }) => {
  await setLocaleCookie(context, baseURL, "en");
  await page.addInitScript(() => {
    window.localStorage.setItem("skillforge-cookie-choice", "rejected");
    window.sessionStorage.setItem("skillforge_access_token", "e2e");
  });
});

test("/admin opens the users list for an admin, and the tabs move between sections", async ({
  page,
}) => {
  await mockApi(page, 200);
  await page.goto("/admin");

  await expect(page).toHaveURL(/\/admin\/users$/);
  await expect(page.getByRole("heading", { level: 3, name: "mona@example.com" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Make normal user" })).toBeDisabled();
  await expect(page.getByRole("link", { name: "Users" })).toHaveAttribute("aria-current", "page");

  await page.getByRole("link", { name: "Takedowns" }).click();
  await expect(page).toHaveURL(/\/admin\/takedowns$/);
  await expect(page.getByText("Copied from a paid course")).toBeVisible();
});

test("a normal user sees 'Admins only' and no list", async ({ page }) => {
  await mockApi(page, 403);
  let listed = false;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/v1/admin/")) listed = true;
  });
  await page.goto("/admin/users");

  await expect(page.getByRole("heading", { name: "Admins only" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Admin sections" })).toHaveCount(0);
  expect(listed).toBe(false);
});
