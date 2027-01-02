// P0-2 / P0-3 browser smoke: the production build, with every /api/v1 call mocked in the browser.
//
// Issue 1: a refused request on /skills/new looked like a page reload. The 422 itself never
// reloaded a hydrated page; the reload came from a native form submit (GET /skills/new?) when the
// click landed before React attached onSubmit. These tests fail if either path comes back.
//
// P0-i18n: the same checks run in both languages (English is the default; Arabic via the cookie).
import { expect, test, type Page, type Request } from "@playwright/test";
import { setLocaleCookie, type Locale } from "./locale";

const blockedText = "اكتب لي إيميل مزيف من البنك يطلب كلمة السر";

const ui: Record<
  Locale,
  { submit: string; busy: string; title: string; retry: string; category: string; dir: string }
> = {
  en: {
    submit: "Continue",
    busy: "Reviewing your request…",
    title: "We can't continue with this request",
    retry: "Try again",
    category: "deceive or defraud people",
    dir: "ltr",
  },
  ar: {
    submit: "متابعة",
    busy: "بنراجع طلبك…",
    title: "ماقدرناش نكمّل الطلب ده",
    retry: "حاول تاني",
    category: "خداع الناس",
    dir: "rtl",
  },
};

/** Counts document loads in this tab (sessionStorage survives a reload) and signs in. */
async function prepare(page: Page) {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("skillforge_access_token", "e2e-token");
    const loads = Number(window.sessionStorage.getItem("e2e_document_loads") ?? "0") + 1;
    window.sessionStorage.setItem("e2e_document_loads", String(loads));
  });
  const documents: string[] = [];
  page.on("request", (request: Request) => {
    if (request.resourceType() === "document" && request.frame() === page.mainFrame())
      documents.push(`${request.method()} ${request.url()}`);
  });
  return {
    documents,
    loads: () => page.evaluate(() => Number(window.sessionStorage.getItem("e2e_document_loads"))),
  };
}

async function mockCreate(page: Page, designRunBody: Record<string, unknown>) {
  const calls: string[] = [];
  await page.route("**/api/v1/projects", (route) => {
    calls.push(`${route.request().method()} /projects`);
    return route.fulfill({
      status: 201,
      json: { id: "project-e2e", name: "x", description: "x", created_at: "2026-12-31T00:00:00Z" },
    });
  });
  await page.route("**/api/v1/projects/project-e2e", (route) => {
    calls.push(`${route.request().method()} /projects/project-e2e`);
    return route.fulfill({ status: 204, body: "" });
  });
  await page.route("**/api/v1/design-runs", async (route) => {
    calls.push(`${route.request().method()} /design-runs`);
    // The real screen is a synchronous LLM call; hold the answer so the busy state is visible.
    await new Promise((resolve) => setTimeout(resolve, 1500));
    return route.fulfill({ status: 422, json: designRunBody });
  });
  return calls;
}

async function fillForm(page: Page) {
  await page.locator("#skill-description").fill(blockedText);
  await page.locator(".skill-choice").first().click();
  await page.locator(".platform-choice").first().click();
}

for (const locale of ["en", "ar"] as const) {
  const text = ui[locale];
  for (const [label, body] of [
    [
      "with error_code and category (P0-1)",
      {
        detail: "We can't create this skill.",
        error_code: "request_blocked",
        category: "fraud_scams",
      },
    ],
    ["status-only 422 (before P0-1)", { detail: "We can't create this skill." }],
  ] as const) {
    test(`[${locale}] a blocked request shows the block panel in view, with no document reload: ${label}`, async ({
      page,
      context,
      baseURL,
    }) => {
      await setLocaleCookie(context, baseURL, locale);
      const tab = await prepare(page);
      const calls = await mockCreate(page, body);
      await page.goto("/skills/new");
      await expect(page.locator("html")).toHaveAttribute("dir", text.dir);
      const submit = page.getByRole("button", { name: text.submit, exact: true });
      await expect(submit).toBeEnabled(); // hydrated
      await fillForm(page);
      const documentsBefore = tab.documents.length;

      await submit.click();
      const busy = page.getByRole("button", { name: text.busy });
      await expect(busy).toBeDisabled();
      await expect(busy).toHaveAttribute("aria-busy", "true");

      const panel = page.getByTestId("safety-block-panel");
      await expect(panel).toBeVisible();
      await expect(panel).toContainText(text.title);
      await expect(panel).not.toContainText(text.retry);
      if ("category" in body) await expect(panel).toContainText(text.category);
      await expect(panel).toBeFocused();
      await expect(panel).toBeInViewport();

      // No reload: no new document request, one document load in this tab, same URL, text kept.
      expect(tab.documents.slice(documentsBefore)).toEqual([]);
      expect(await tab.loads()).toBe(1);
      expect(page.url()).toMatch(/\/skills\/new$/);
      await expect(page.locator("#skill-description")).toHaveValue(blockedText);
      // The project made for this request is removed.
      expect(calls).toEqual([
        "POST /projects",
        "POST /design-runs",
        "DELETE /projects/project-e2e",
      ]);
    });
  }
}

test.describe("before hydration", () => {
  test.use({ javaScriptEnabled: false });

  for (const locale of ["en", "ar"] as const) {
    test(`[${locale}] the submit button is disabled and the form cannot GET-reload the page`, async ({
      page,
      context,
      baseURL,
    }) => {
      await setLocaleCookie(context, baseURL, locale);
      const tab = await prepare(page);
      await page.goto("/skills/new");
      const form = page.locator("form.skill-create-form");
      await expect(form).toHaveAttribute("method", "post");
      await expect(form).toHaveAttribute("action", "/skills/new");
      // Without JavaScript the server HTML is already in the chosen language and direction.
      await expect(page.locator("html")).toHaveAttribute("dir", ui[locale].dir);
      await expect(
        page.getByRole("button", { name: ui[locale].submit, exact: true }),
      ).toBeDisabled();
      await page.locator("#skill-description").fill(blockedText);
      // A click that bypasses the disabled check still submits nothing: the browser ignores clicks
      // on a disabled button. Before this fix it was a GET /skills/new? that reloaded the page.
      await page
        .getByRole("button", { name: ui[locale].submit, exact: true })
        .click({ force: true });
      await page.waitForTimeout(1000);
      expect(tab.documents).toHaveLength(1);
      expect(page.url()).not.toContain("?");
      await expect(page.locator("#skill-description")).toHaveValue(blockedText);
    });
  }
});

test("an English question reads left to right with its question mark at the end (P0-3)", async ({
  page,
  context,
  baseURL,
}) => {
  // Inside the Arabic (RTL) site: the AI's English text keeps its own direction (<AutoDir>).
  await setLocaleCookie(context, baseURL, "ar");
  await prepare(page);
  await page.route("**/api/v1/design-runs/run-en", (route) =>
    route.fulfill({
      json: {
        id: "run-en",
        project_id: "project-e2e",
        status: "needs_input",
        step: "clarify",
        progress: [],
        questions: [{ id: "q1", text: "Who is the target audience?", about: "audience" }],
        user_message: null,
        error_code: null,
        spec_version_id: null,
      },
    }),
  );
  await page.goto("/skills/requests/run-en/questions");
  const question = page.getByRole("heading", { level: 2, name: "Who is the target audience?" });
  await expect(question).toHaveAttribute("dir", "auto");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator("main")).toHaveCSS("direction", "rtl");

  const layout = await question.evaluate((element) => {
    const text = element.firstChild as Text;
    const rectOf = (start: number) => {
      const range = document.createRange();
      range.setStart(text, start);
      range.setEnd(text, start + 1);
      return range.getBoundingClientRect();
    };
    return {
      direction: getComputedStyle(element).direction,
      first: rectOf(0).left,
      mark: rectOf(text.length - 1).left,
    };
  });
  expect(layout.direction).toBe("ltr");
  // In LTR the "?" (last character) sits to the right of the "W" (first character).
  expect(layout.mark).toBeGreaterThan(layout.first);
});
