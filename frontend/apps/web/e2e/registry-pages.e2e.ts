// P0-0 browser smoke: the library, skill detail and package preview pages load real API data.
// Production build, every /api/v1 call mocked in the browser (see playwright.config.ts).
import { expect, test, type Page } from "@playwright/test";
import { setLocaleCookie } from "./locale";

// P0-i18n: these checks read the Arabic text, so they run with the Arabic locale cookie.
test.beforeEach(async ({ context, baseURL }) => {
  await setLocaleCookie(context, baseURL, "ar");
});

const skill = {
  id: "skill-e2e",
  user_id: "user-e2e",
  name: "Code reviewer",
  description: "Reviews pull requests.",
  is_public: true,
  created_at: "2026-12-01T00:00:00Z",
};

async function mockPath(page: Page, pathname: string, json: unknown, status = 200) {
  await page.route(
    (url) => url.pathname === pathname,
    (route) => route.fulfill({ status, json }),
  );
}

// A returning visitor: the cookie banner would otherwise cover the links.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    window.localStorage.setItem("skillforge-cookie-choice", "rejected"),
  );
});

test("the library shows the empty state for an empty registry", async ({ page }) => {
  await mockPath(page, "/api/v1/registry/skills", []);
  await page.goto("/library");

  await expect(page.getByRole("heading", { name: "لسه مفيش مهارات منشورة" })).toBeVisible();
});

test("a library skill opens its detail page with the latest version", async ({ page }) => {
  await mockPath(page, "/api/v1/registry/skills", [skill]);
  await mockPath(page, "/api/v1/registry/skills/skill-e2e", skill);
  await mockPath(page, "/api/v1/registry/skills/skill-e2e/versions", [
    {
      id: "version-e2e",
      skill_id: "skill-e2e",
      version_number: 2,
      created_at: "2026-12-02T00:00:00Z",
      spec_data: {
        skill: { title: "Code reviewer", summary: "Reviews pull requests.", domain: "technology" },
        targets: ["claude_code"],
        sources: [],
      },
    },
  ]);
  await mockPath(page, "/api/v1/registry/skills/skill-e2e/versions/version-e2e/ratings/summary", {
    skill_version_id: "version-e2e",
    rating_count: 0,
    average_score: null,
  });
  await page.goto("/library");

  await page.getByRole("link", { name: "التفاصيل" }).click();
  await expect(page).toHaveURL(/\/library\/skill-e2e$/);
  const title = page.getByRole("heading", { level: 1, name: "Code reviewer" });
  await expect(title).toBeVisible();
  await expect(title).toHaveAttribute("dir", "auto");
  await expect(page.getByText("الإصدار الحالي · v2")).toBeVisible();
});

test("an unknown skill shows the not-found state", async ({ page }) => {
  await mockPath(page, "/api/v1/registry/skills/missing", { detail: "Skill not found" }, 404);
  await mockPath(page, "/api/v1/registry/skills/missing/versions", { detail: "Not found" }, 404);
  await page.goto("/library/missing");

  await expect(page.getByRole("heading", { level: 1, name: "المهارة دي مش موجودة" })).toBeVisible();
  await expect(page.getByText("Skill not found")).toHaveCount(0);
});

test("the package preview lists the files from GET /runs/{id}/files", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("skillforge_access_token", "e2e"));
  await mockPath(page, "/api/v1/runs/compile-e2e/files", {
    compilation_id: "compile-e2e",
    target_platform: "claude_code",
    checksum: "abc",
    file_count: 1,
    files: [{ path: "SKILL.md", size_bytes: 14, checksum: "c1", content: "# Code reviewer" }],
  });
  await page.goto("/skills/compile-e2e/preview");

  await expect(page.getByText("# Code reviewer")).toBeVisible();
  await expect(page.getByText("ملف واحد · Claude Code")).toBeVisible();
});

async function mockDetail(page: Page, targets: string[]) {
  await mockPath(page, "/api/v1/registry/skills/skill-e2e", skill);
  await mockPath(page, "/api/v1/registry/skills/skill-e2e/versions", [
    {
      id: "version-e2e",
      skill_id: "skill-e2e",
      version_number: 2,
      created_at: "2026-12-02T00:00:00Z",
      spec_data: {
        skill: { title: "Code reviewer", summary: "Reviews pull requests.", domain: "technology" },
        targets,
        sources: [],
      },
    },
  ]);
  await mockPath(page, "/api/v1/registry/skills/skill-e2e/versions/version-e2e/ratings/summary", {
    skill_version_id: "version-e2e",
    rating_count: 0,
    average_score: null,
  });
}

test("the detail page downloads the picked platform's package", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("skillforge_access_token", "e2e"));
  await mockDetail(page, ["claude", "codex"]);
  const asked: URL[] = [];
  await page.route(
    (url) => url.pathname === "/api/v1/registry/skills/skill-e2e/versions/2/package",
    (route) => {
      asked.push(new URL(route.request().url()));
      return route.fulfill({
        status: 200,
        contentType: "application/zip",
        headers: { "content-disposition": 'attachment; filename="code-reviewer-v2-codex.zip"' },
        body: "zip-bytes",
      });
    },
  );
  await page.goto("/library/skill-e2e");

  await page.getByLabel("منصة الحزمة").selectOption("codex");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "تنزيل الحزمة" }).click();
  expect((await download).suggestedFilename()).toBe("code-reviewer-v2-codex.zip");
  expect(asked.map((url) => url.searchParams.get("platform"))).toEqual(["codex"]);
});

test("a retention-removed package shows the Arabic 410 text", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("skillforge_access_token", "e2e"));
  await mockDetail(page, ["claude"]);
  await mockPath(
    page,
    "/api/v1/registry/skills/skill-e2e/versions/2/package",
    { detail: "Package removed by retention" },
    410,
  );
  await page.goto("/library/skill-e2e");

  await page.getByRole("button", { name: "تنزيل حزمة Claude Code" }).click();
  // Next's route announcer is also role="alert", so pick ours by its text.
  await expect(
    page.getByRole("alert").filter({ hasText: "ماقدرناش ننزّل حزمة Claude Code." }),
  ).toContainText("الحزمة دي اتمسحت حسب سياسة الاحتفاظ");
  await expect(page.getByText("Package removed by retention")).toHaveCount(0);
});
