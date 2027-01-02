import { fireEvent, render, screen, waitFor, within } from "./render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { createProject, deleteProject, createDesignRun, getDesignRun, answerDesignRun, router } =
  vi.hoisted(() => ({
    createProject: vi.fn(),
    deleteProject: vi.fn(),
    createDesignRun: vi.fn(),
    getDesignRun: vi.fn(),
    answerDesignRun: vi.fn(),
    router: { push: vi.fn(), replace: vi.fn(), refresh: vi.fn() },
  }));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/projects", () => ({
  projectsApi: () => ({ create: createProject, delete: deleteProject }),
}));
vi.mock("@/lib/api/design-runs", () => ({
  designRunsApi: () => ({ create: createDesignRun, get: getDesignRun, answer: answerDesignRun }),
}));

import Home from "@/app/page";
import ErrorState from "@/app/error";
import NotFound from "@/app/not-found";
import NewSkillPage from "@/app/skills/new/page";
import JobProgressPage from "@/app/skills/jobs/[jobId]/progress-page";
import QuestionsWizard from "@/app/skills/requests/[requestId]/questions/questions-wizard";
import CookieConsent from "@/components/cookie-consent";

const arabic = /[\u0600-\u06FF]/;

function apiResult<T>(data: T, status = 200) {
  return { data, error: undefined, response: { ok: true, status } };
}
function apiError(status: number, body: unknown) {
  return { data: undefined, error: body, response: { ok: false, status, headers: new Headers() } };
}
function run(status: string, questions: { id: string; text: string; about: string }[] = []) {
  return {
    id: "run-1",
    project_id: "project-1",
    status,
    step: null,
    progress: [],
    questions,
    user_message: "The request was blocked.",
    error_code: status === "blocked" ? "request_blocked" : null,
  };
}

/** The page's text without the toggle, whose label is the other language by design. */
function pageText(container: HTMLElement) {
  const copy = container.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('[data-testid="language-toggle"]').forEach((node) => node.remove());
  return copy.textContent ?? "";
}

beforeEach(() => {
  for (const mock of [createProject, deleteProject, createDesignRun, getDesignRun, answerDesignRun])
    mock.mockReset();
  router.push.mockReset();
  router.replace.mockReset();
  router.refresh.mockReset();
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.sessionStorage.setItem("skillforge_access_token", "test-token");
});
afterEach(() => {
  document.cookie = "skillforge-locale=; Path=/; Max-Age=0";
  document.documentElement.removeAttribute("lang");
  document.documentElement.removeAttribute("dir");
});

describe("P0-i18n home", () => {
  it("renders in English, with the عربي toggle in the header", () => {
    const { container } = render(<Home />, { locale: "en" });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Welcome,What would you like to make?",
    );
    expect(screen.getByRole("link", { name: "Skill library" })).toHaveAttribute("href", "/library");
    const toggle = screen.getByRole("button", { name: "عربي" });
    expect(toggle.closest("header")).not.toBeNull();
    expect(within(toggle).getByText("عربي")).toHaveAttribute("lang", "ar");
    expect(toggle).toHaveAttribute("title", "Switch the site to Arabic");
    expect(pageText(container)).not.toMatch(arabic);
  });

  it("renders in Arabic, with the EN toggle", () => {
    render(<Home />, { locale: "ar" });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("أهلًا بك،");
    expect(within(screen.getByRole("button", { name: "EN" })).getByText("EN")).toHaveAttribute(
      "lang",
      "en",
    );
  });

  it("the toggle switches the whole page and <html> at once, saves the cookie, keeps the draft", () => {
    render(<Home />, { locale: "en" });
    const prompt = screen.getByLabelText("Write your idea");
    fireEvent.change(prompt, { target: { value: "review my pull requests" } });

    fireEvent.click(screen.getByRole("button", { name: "عربي" }));

    expect(document.documentElement).toHaveAttribute("lang", "ar");
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    expect(document.cookie).toContain("skillforge-locale=ar");
    expect(router.refresh).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("ما الذي تريد أن تصنعه؟");
    expect(screen.getByLabelText("اكتب فكرتك")).toHaveValue("review my pull requests");

    fireEvent.click(screen.getByRole("button", { name: "EN" }));
    expect(document.documentElement).toHaveAttribute("dir", "ltr");
    expect(document.cookie).toContain("skillforge-locale=en");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "What would you like to make?",
    );
  });

  it("the English create suggestion starts English text", () => {
    render(<Home />, { locale: "en" });
    fireEvent.click(screen.getByRole("button", { name: /Create a new skill/ }));
    expect(screen.getByLabelText("Write your idea")).toHaveValue(
      "I want to create a new skill that helps me ",
    );
  });
});

describe("P0-i18n new skill", () => {
  function fillAndSubmit() {
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Review my React code" } });
    fireEvent.click(document.querySelector(".skill-choice")!);
    fireEvent.click(document.querySelector(".platform-choice")!);
    fireEvent.submit(document.querySelector(".skill-create-form")!);
  }

  it("renders in English, with the counter in English plurals", () => {
    const { container } = render(<NewSkillPage />, { locale: "en" });
    expect(screen.getByRole("heading", { name: "What skill do you need?" })).toBeInTheDocument();
    expect(screen.getByText("0 characters")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "a" } });
    expect(screen.getByText("1 character")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Job role/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to home" })).toHaveAttribute("href", "/");
    expect(pageText(container)).not.toMatch(arabic);
  });

  it("renders in Arabic with the Arabic plural forms", () => {
    render(<NewSkillPage />, { locale: "ar" });
    expect(screen.getByRole("heading", { name: "إيه المهارة اللي محتاجها؟" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "ab" } });
    expect(screen.getByText("حرفان")).toBeInTheDocument();
  });

  it("in English, still sends the Arabic request prefix and kind, and shows an English block", async () => {
    createProject.mockResolvedValue(apiResult({ id: "project-1" }, 201));
    deleteProject.mockResolvedValue(apiResult(undefined, 204));
    createDesignRun.mockResolvedValue(
      apiError(422, { detail: "blocked", error_code: "request_blocked", category: "fraud_scams" }),
    );
    render(<NewSkillPage />, { locale: "en" });
    fillAndSubmit();

    expect(
      await screen.findByRole("heading", { name: "We can't continue with this request" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The request could help deceive or defraud people.")).toBeVisible();
    expect(createDesignRun).toHaveBeenCalledWith(
      expect.objectContaining({ request: "نوع المهارة: دور وظيفي\n\nReview my React code" }),
    );
    expect(createProject).toHaveBeenCalledWith(
      expect.objectContaining({ name: "دور وظيفي — Review my React code" }),
    );
  });

  it("an error already on screen changes language with the toggle", async () => {
    createProject.mockResolvedValue(apiError(503, { detail: "down" }));
    render(<NewSkillPage />, { locale: "en" });
    fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "We couldn't create the project. The service isn't available right now.",
    );
    fireEvent.click(screen.getByRole("button", { name: "عربي" }));
    expect(screen.getByRole("alert")).toHaveTextContent("ماقدرناش ننشئ المشروع.");
  });
});

describe("P0-i18n questions", () => {
  const questions = [{ id: "q1", text: "Who will read the report?", about: "audience" }];

  it("renders in English", async () => {
    getDesignRun.mockResolvedValue(apiResult(run("needs_input", questions)));
    const { container } = render(<QuestionsWizard requestId="run-1" />, { locale: "en" });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Let's clear up a few details" }),
    ).toBeInTheDocument();
    expect(screen.getByText("1 question")).toBeInTheDocument();
    expect(screen.getByText("Audience")).toHaveAttribute("dir", "auto");
    expect(screen.getByRole("button", { name: "Send answers" })).toBeInTheDocument();
    expect(screen.getByText("Request ID:")).toBeInTheDocument();
    expect(pageText(container)).not.toMatch(arabic);
  });

  it("renders in Arabic, and keeps the question's own direction", async () => {
    getDesignRun.mockResolvedValue(apiResult(run("needs_input", questions)));
    render(<QuestionsWizard requestId="run-1" />, { locale: "ar" });
    const question = await screen.findByRole("heading", { level: 2 });
    expect(question).toHaveAttribute("dir", "auto");
    expect(screen.getByText("عدد الأسئلة: 1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "إرسال الإجابات" })).toBeInTheDocument();
  });

  it("shows refused answers as an English block panel", async () => {
    getDesignRun.mockResolvedValue(apiResult(run("needs_input", questions)));
    answerDesignRun.mockResolvedValue(apiError(422, { detail: "no", error_code: "request_blocked" }));
    render(<QuestionsWizard requestId="run-1" />, { locale: "en" });
    fireEvent.click(await screen.findByRole("button", { name: "Send answers" }));
    expect(await screen.findByTestId("safety-block-panel")).toHaveTextContent(
      "The safety check stopped this request, so we won't make a skill from it.",
    );
  });
});

describe("P0-i18n progress", () => {
  it("renders a run that needs input in English", async () => {
    getDesignRun.mockResolvedValue(
      apiResult(run("needs_input", [{ id: "q1", text: "Q?", about: "scope" }])),
    );
    const { container } = render(<JobProgressPage jobId="run-1" />, { locale: "en" });
    expect(
      await screen.findByRole("heading", { level: 1, name: "The job needs your answers" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The job is waiting for your answer to 1 question.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Answer the questions" })).toHaveAttribute(
      "href",
      "/skills/requests/run-1/questions",
    );
    expect(pageText(container)).not.toMatch(arabic);
  });

  it("renders a blocked run in English and in Arabic, never its English user_message", async () => {
    getDesignRun.mockResolvedValue(apiResult(run("blocked")));
    const { unmount } = render(<JobProgressPage jobId="run-1" />, { locale: "en" });
    expect(await screen.findByTestId("safety-block-panel")).toHaveTextContent(
      "We can't continue with this request",
    );
    expect(screen.queryByText("The request was blocked.")).toBeNull();
    unmount();

    render(<JobProgressPage jobId="run-1" />, { locale: "ar" });
    expect(await screen.findByTestId("safety-block-panel")).toHaveTextContent(
      "ماقدرناش نكمّل الطلب ده",
    );
  });
});

describe("P0-i18n route states and cookie banner", () => {
  it("not-found and error render in English", () => {
    render(<NotFound />, { locale: "en" });
    expect(screen.getByRole("heading", { name: "This page doesn't exist" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Explore the skill library" })).toBeInTheDocument();
    render(<ErrorState error={Object.assign(new Error("x"), { digest: "d1" })} reset={vi.fn()} />, {
      locale: "en",
    });
    expect(screen.getByRole("alert")).toHaveTextContent("The page couldn't finish loading");
    expect(screen.getByRole("alert")).toHaveTextContent("Error code: d1");
  });

  it("the cookie banner renders in English", async () => {
    const { container } = render(<CookieConsent />, { locale: "en" });
    expect(await screen.findByRole("region", { name: "Cookie choice" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read the privacy policy" })).toBeInTheDocument();
    expect(pageText(container)).not.toMatch(arabic);
  });
});
