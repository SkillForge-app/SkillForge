// P0-6 browser smoke: the library match step. Production build, every /api/v1 call mocked.
import { expect, test, type Page, type Route } from "@playwright/test";
import { setLocaleCookie } from "./locale";

// P0-i18n: these checks read the Arabic text, so they run with the Arabic locale cookie.
test.beforeEach(async ({ context, baseURL }) => {
  await setLocaleCookie(context, baseURL, "ar");
});

const runId = "run-e2e";

function run(status: string) {
  return {
    id: runId,
    project_id: "project-e2e",
    status,
    step: "design",
    progress: [],
    questions: [],
    user_message: null,
    error_code: null,
    issues: [],
    usage: {},
    spec_version_id: status === "completed" ? "spec-e2e" : null,
    gap_check_enabled: true,
    gap_decision: null,
  };
}

const spec = {
  spec_version: "1.0",
  skill: {
    name: "review-nda",
    version: "1.0",
    title: "NDA reviewer",
    kind: "task",
    domain: "legal/contracts",
    summary: "Reviews NDAs.",
  },
  targets: ["claude"],
  sources: [],
};

async function json(page: Page, pathname: string, handler: (route: Route) => unknown) {
  await page.route((url) => url.pathname === pathname, handler as (route: Route) => Promise<void>);
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("skillforge-cookie-choice", "rejected");
    window.sessionStorage.setItem("skillforge_access_token", "e2e");
  });
});

test("503 from the gap check: the job page continues as a new skill with no click", async ({
  page,
}) => {
  let status = "awaiting_decision";
  const decisions: unknown[] = [];
  await json(page, `/api/v1/design-runs/${runId}`, (route) => route.fulfill({ json: run(status) }));
  await json(page, `/api/v1/design-runs/${runId}/gap-check`, (route) =>
    route.fulfill({ status: 503, json: { detail: "Gap check unavailable" } }),
  );
  await json(page, `/api/v1/design-runs/${runId}/decision`, (route) => {
    decisions.push(route.request().postDataJSON());
    status = "completed";
    return route.fulfill({ status: 202, json: run("queued") });
  });
  await page.goto(`/skills/jobs/${runId}`);

  await expect(page.getByRole("link", { name: /عرض النتيجة/ })).toBeVisible();
  expect(decisions).toEqual([{ action: "generate" }]);
  await expect(page).toHaveURL(new RegExp(`/skills/jobs/${runId}$`));
  await expect(page.getByText("Gap check unavailable")).toHaveCount(0);
});

test("a real candidate: the match page offers it, and reuse opens the library skill", async ({
  page,
}) => {
  const decisions: unknown[] = [];
  await json(page, `/api/v1/design-runs/${runId}`, (route) =>
    route.fulfill({ json: run("awaiting_decision") }),
  );
  await json(page, `/api/v1/design-runs/${runId}/gap-check`, (route) =>
    route.fulfill({
      json: {
        verdict: "exists",
        matches: [
          {
            skill_id: "skill-e2e",
            version_id: "version-e2e",
            version_number: 2,
            score: 0.91,
            skill: {
              id: "registry:skill-e2e/version-e2e",
              name: "review-nda",
              title: "NDA reviewer",
              description: "Reviews NDAs.",
              kind: "task",
              domain: "legal/contracts",
            },
            spec,
          },
        ],
        exists_threshold: 0.8,
        similar_threshold: 0.6,
        model: "embed",
        settings_version: "v1",
      },
    }),
  );
  await json(page, `/api/v1/design-runs/${runId}/decision`, (route) => {
    decisions.push(route.request().postDataJSON());
    return route.fulfill({ status: 202, json: run("completed") });
  });
  const skill = {
    id: "skill-e2e",
    user_id: "user-e2e",
    name: "review-nda",
    description: "Reviews NDAs.",
    is_public: true,
    created_at: "2026-12-01T00:00:00Z",
  };
  await json(page, "/api/v1/registry/skills/skill-e2e", (route) => route.fulfill({ json: skill }));
  await json(page, "/api/v1/registry/skills/skill-e2e/versions", (route) =>
    route.fulfill({
      json: [
        {
          id: "version-e2e",
          skill_id: "skill-e2e",
          version_number: 2,
          created_at: "2026-12-02T00:00:00Z",
          spec_data: spec,
        },
      ],
    }),
  );
  await json(
    page,
    "/api/v1/registry/skills/skill-e2e/versions/version-e2e/ratings/summary",
    (route) =>
      route.fulfill({
        json: { skill_version_id: "version-e2e", rating_count: 0, average_score: null },
      }),
  );
  await page.goto(`/skills/jobs/${runId}`);

  await expect(page).toHaveURL(new RegExp(`/skills/requests/${runId}/match$`));
  await expect(page.getByRole("heading", { name: "NDA reviewer" })).toBeVisible();
  await page.getByRole("button", { name: /استخدم المهارة دي/ }).click();

  await expect(page).toHaveURL(/\/library\/skill-e2e$/);
  expect(decisions).toEqual([
    { action: "use_existing", skill_id: "skill-e2e", version_id: "version-e2e" },
  ]);
  await expect(page.getByRole("heading", { level: 1, name: "NDA reviewer" })).toBeVisible();
});
