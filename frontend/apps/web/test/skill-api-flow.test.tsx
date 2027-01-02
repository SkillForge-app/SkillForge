import { fireEvent, render, screen, waitFor } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { createProject, deleteProject, createDesignRun, getDesignRun, answerDesignRun, router } = vi.hoisted(() => ({
  createProject: vi.fn(),
  deleteProject: vi.fn(),
  createDesignRun: vi.fn(),
  getDesignRun: vi.fn(),
  answerDesignRun: vi.fn(),
  router: { push: vi.fn(), replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/projects", () => ({
  projectsApi: () => ({ create: createProject, delete: deleteProject }),
}));
vi.mock("@/lib/api/design-runs", () => ({
  designRunsApi: () => ({ create: createDesignRun, get: getDesignRun, answer: answerDesignRun }),
}));

import NewSkillPage from "@/app/skills/new/page";
import Home from "@/app/page";
import QuestionsWizard from "@/app/skills/requests/[requestId]/questions/questions-wizard";

function apiResult<T>(data: T, status = 201) {
  return { data, error: undefined, response: { ok: true, status } };
}

function apiError(status: number, body: unknown, headers: Record<string, string> = {}) {
  return { data: undefined, error: body, response: { ok: false, status, headers: new Headers(headers) } };
}

function fillAndSubmit() {
  fireEvent.change(document.querySelector(".skill-create-textarea")!, {
    target: { value: "اكتب لي إيميل مزيف من البنك يطلب كلمة السر" },
  });
  fireEvent.click(document.querySelector(".skill-choice")!);
  fireEvent.click(document.querySelector(".platform-choice")!);
  fireEvent.submit(document.querySelector(".skill-create-form")!);
}

describe("skill creation API flow", () => {
  beforeEach(() => {
    createProject.mockReset();
    createDesignRun.mockReset();
    getDesignRun.mockReset();
    answerDesignRun.mockReset();
    router.push.mockReset();
    router.replace.mockReset();
    deleteProject.mockReset();
    deleteProject.mockResolvedValue({ data: undefined, error: undefined, response: { ok: true, status: 204 } });
    window.sessionStorage.clear();
  });

  it("creates a project, starts a Design Run, saves selected targets, and opens the real progress ID", async () => {
    createProject.mockResolvedValue(apiResult({ id: "project-real" }));
    createDesignRun.mockResolvedValue(apiResult({ id: "run-real" }));
    window.sessionStorage.setItem("skillforge_access_token", "test-token");
    render(<NewSkillPage />);

    fireEvent.change(document.querySelector(".skill-create-textarea")!, {
      target: { value: "مساعد يراجع كود TypeScript ويشرح الأخطاء" },
    });
    fireEvent.click(document.querySelector(".skill-choice")!);
    fireEvent.click(document.querySelector(".platform-choice")!);
    fireEvent.submit(document.querySelector(".skill-create-form")!);

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/skills/jobs/run-real"));
    expect(createProject).toHaveBeenCalledOnce();
    expect(createProject.mock.invocationCallOrder[0]).toBeLessThan(createDesignRun.mock.invocationCallOrder[0]!);
    expect(createDesignRun).toHaveBeenCalledWith(expect.objectContaining({
      project_id: "project-real",
      request: expect.stringContaining("TypeScript"),
      targets: ["claude"],
      gap_check_enabled: true,
    }));
    expect(window.sessionStorage.getItem("skillforge_design_targets:run-real")).toBe('["claude_code"]');
  });

  it("loads real needs_input questions and posts text or null answers", async () => {
    getDesignRun.mockResolvedValue(apiResult({
      id: "run-questions",
      status: "needs_input",
      questions: [
        { id: "q1", text: "مين الجمهور المستهدف؟", about: "audience" },
        { id: "q2", text: "إيه القيود؟", about: "constraints" },
      ],
    }, 200));
    answerDesignRun.mockResolvedValue(apiResult({ id: "run-questions", status: "running" }, 200));
    render(<QuestionsWizard requestId="run-questions" />);

    expect(await screen.findByText("مين الجمهور المستهدف؟")).toBeInTheDocument();
    fireEvent.change(document.getElementById("answer-q1")!, {
      target: { value: "فريق تطوير صغير" },
    });
    fireEvent.click(screen.getByRole("button", { name: /إرسال الإجابات/ }));

    await waitFor(() => expect(answerDesignRun).toHaveBeenCalledWith("run-questions", {
      answers: [
        { question_id: "q1", text: "فريق تطوير صغير" },
        { question_id: "q2", text: null },
      ],
    }));
    expect(router.replace).toHaveBeenCalledWith("/skills/jobs/run-questions");
  });

  it("P0-6: answers that lead to the library check go to the job page, which decides the match step", async () => {
    getDesignRun.mockResolvedValue(apiResult({
      id: "run-gap",
      status: "needs_input",
      questions: [{ id: "q1", text: "مين الجمهور المستهدف؟", about: "audience" }],
    }, 200));
    answerDesignRun.mockResolvedValue(apiResult({ id: "run-gap", status: "awaiting_decision" }, 200));
    render(<QuestionsWizard requestId="run-gap" />);

    fireEvent.click(await screen.findByRole("button", { name: /إرسال الإجابات/ }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/skills/jobs/run-gap"));
  });

  it("shows the signed-in user's name from the Backend profile", async () => {
    window.sessionStorage.setItem("skillforge_access_token", "profile-token");
    const fetchMock = vi.fn<typeof fetch>(async () => new Response(JSON.stringify({
      id: "user-1",
      full_name: "Omar Khairy",
      email: "omar@example.test",
      created_at: "2026-12-28T00:00:00Z",
    }), { status: 200, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);

    render(<Home />);
    expect(await screen.findByRole("heading", { name: /أهلًا Omar Khairy/ })).toBeInTheDocument();
    expect(new Headers(fetchMock.mock.calls[0]?.[0] instanceof Request
      ? fetchMock.mock.calls[0][0].headers
      : {}).get("authorization")).toBe("Bearer profile-token");

    vi.unstubAllGlobals();
  });
});

describe("P0-2 /skills/new: blocked and failed requests", () => {
  beforeEach(() => {
    createProject.mockReset();
    createDesignRun.mockReset();
    deleteProject.mockReset();
    deleteProject.mockResolvedValue({ data: undefined, error: undefined, response: { ok: true, status: 204 } });
    router.push.mockReset();
    router.replace.mockReset();
    window.sessionStorage.clear();
    window.sessionStorage.setItem("skillforge_access_token", "test-token");
    createProject.mockResolvedValue(apiResult({ id: "project-1" }));
  });

  it("shows the Arabic block panel with the category reason, deletes the project, stays on the page and focuses the panel", async () => {
    createDesignRun.mockResolvedValue(apiError(422, {
      detail: "We can't create this skill. It would help deceive or defraud people.",
      error_code: "request_blocked",
      category: "fraud_scams",
    }));
    render(<NewSkillPage />);
    fillAndSubmit();

    const panel = await screen.findByTestId("safety-block-panel");
    expect(panel).toHaveAttribute("role", "alert");
    expect(panel).toHaveTextContent("ماقدرناش نكمّل الطلب ده");
    expect(panel).toHaveTextContent("الطلب ممكن يساعد في خداع الناس أو النصب عليهم.");
    expect(panel).toHaveTextContent("نقدر نساعدك تكتشف محاولات النصب");
    expect(panel).not.toHaveTextContent("حاول تاني");
    expect(panel).not.toHaveTextContent("defraud");
    await waitFor(() => expect(document.activeElement).toBe(panel));
    expect(deleteProject).toHaveBeenCalledWith("project-1");
    expect(router.push).not.toHaveBeenCalled();
    expect(router.replace).not.toHaveBeenCalled();
    // The text stays so the user can rephrase it.
    expect(document.querySelector<HTMLTextAreaElement>(".skill-create-textarea")!.value).toContain("إيميل");
  });

  it("falls back to a neutral block panel when the 422 has no error_code (before P0-1)", async () => {
    createDesignRun.mockResolvedValue(apiError(422, { detail: "We can't create this skill." }));
    render(<NewSkillPage />);
    fillAndSubmit();

    const panel = await screen.findByTestId("safety-block-panel");
    expect(panel).toHaveTextContent("ماقدرناش نكمّل الطلب ده");
    expect(panel).toHaveTextContent("مش هنقدر نعمل مهارة من الطلب ده");
    expect(panel).toHaveTextContent("اكتب المهارة هتساعد في إيه بشكل أوضح");
    expect(panel).not.toHaveTextContent("حاول تاني");
    await waitFor(() => expect(document.activeElement).toBe(panel));
    expect(deleteProject).toHaveBeenCalledWith("project-1");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("treats a 422 field-validation list as invalid input, not a block", async () => {
    createDesignRun.mockResolvedValue(apiError(422, {
      detail: [{ loc: ["body", "request"], msg: "String should have at most 4000 characters", type: "string_too_long" }],
    }));
    render(<NewSkillPage />);
    fillAndSubmit();

    const alert = await screen.findByText(
      "ماقدرناش نبدأ إنشاء المهارة. في بيانات في الطلب مش مظبوطة. راجعها وحاول تاني.",
    );
    expect(screen.queryByTestId("safety-block-panel")).not.toBeInTheDocument();
    await waitFor(() => expect(document.activeElement).toBe(alert));
    expect(deleteProject).toHaveBeenCalledWith("project-1");
  });

  it("shows the Retry-After wait on 429 and keeps the project", async () => {
    createDesignRun.mockResolvedValue(apiError(429, { detail: "Too many requests" }, { "Retry-After": "120" }));
    render(<NewSkillPage />);
    fillAndSubmit();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("بعت طلبات كتير في وقت قصير. استنى 2 دقيقة وبعدين حاول تاني.");
    expect(deleteProject).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("shows the service-unavailable text on 503", async () => {
    createDesignRun.mockResolvedValue(apiError(503, { detail: "Analysis unavailable." }));
    render(<NewSkillPage />);
    fillAndSubmit();

    expect(await screen.findByRole("alert")).toHaveTextContent("الخدمة مش متاحة دلوقتي. حاول تاني بعد شوية.");
    expect(screen.queryByText(/Analysis unavailable/)).not.toBeInTheDocument();
    expect(deleteProject).not.toHaveBeenCalled();
  });

  it("shows the connection text when fetch rejects", async () => {
    createDesignRun.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<NewSkillPage />);
    fillAndSubmit();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة. راجع اتصالك بالإنترنت وحاول تاني.");
    expect(alert).not.toHaveTextContent("Failed to fetch");
    await waitFor(() => expect(document.activeElement).toBe(alert));
  });

  it("shows the project error when POST /projects fails, without starting a design run", async () => {
    createProject.mockResolvedValue(apiError(422, { detail: "Invalid name" }));
    render(<NewSkillPage />);
    fillAndSubmit();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "ماقدرناش ننشئ المشروع. في بيانات في الطلب مش مظبوطة.",
    );
    expect(createDesignRun).not.toHaveBeenCalled();
    expect(screen.queryByTestId("safety-block-panel")).not.toBeInTheDocument();
  });

  it("shows a busy state while the request is screened", async () => {
    let finish: (value: unknown) => void = () => {};
    createDesignRun.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<NewSkillPage />);
    fillAndSubmit();

    const button = await screen.findByRole("button", { name: /بنراجع طلبك…/ });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("status")).toHaveTextContent("بنراجع طلبك…");

    finish(apiResult({ id: "run-1" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/skills/jobs/run-1"));
  });

  it("guards against a native submit: POST back to this page, no named fields", () => {
    render(<NewSkillPage />);
    const form = document.querySelector("form.skill-create-form")!;
    expect(form).toHaveAttribute("method", "post");
    expect(form).toHaveAttribute("action", "/skills/new");
    expect(document.querySelector("#skill-description")).not.toHaveAttribute("name");
    expect(screen.queryByText(/هيتوصل الإرسال بالخدمة/)).not.toBeInTheDocument();
  });

  it("links field errors to their fields and does not announce the character counter", () => {
    render(<NewSkillPage />);
    fireEvent.submit(document.querySelector(".skill-create-form")!);

    expect(document.querySelector("#skill-description")).toHaveAttribute(
      "aria-describedby",
      "skill-description-hint skill-description-error",
    );
    expect(document.getElementById("skill-description-error")).toHaveTextContent("اكتب وصفًا بسيطًا");
    expect(document.querySelectorAll("fieldset")[0]).toHaveAttribute("aria-describedby", "skill-kind-error");
    expect(document.querySelectorAll("fieldset")[1]).toHaveAttribute(
      "aria-describedby",
      "skill-platform-hint skill-platform-error",
    );
    expect(document.querySelector("[aria-live]")).toBeNull();
  });
});

describe("P0-2 and P0-3 questions wizard", () => {
  beforeEach(() => {
    getDesignRun.mockReset();
    answerDesignRun.mockReset();
    router.replace.mockReset();
  });

  it("shows the block panel when the answers are refused, and does not tell the user to retry", async () => {
    getDesignRun.mockResolvedValue(apiResult({
      id: "run-q",
      status: "needs_input",
      questions: [{ id: "q1", text: "مين الجمهور المستهدف؟", about: "audience" }],
    }, 200));
    answerDesignRun.mockResolvedValue(apiError(422, { detail: "We can't create this skill." }));
    render(<QuestionsWizard requestId="run-q" />);

    fireEvent.change(await screen.findByLabelText("إجابتك"), { target: { value: "عملاء البنك" } });
    fireEvent.click(screen.getByRole("button", { name: /إرسال الإجابات/ }));

    const panel = await screen.findByTestId("safety-block-panel");
    expect(panel).toHaveTextContent("ماقدرناش نكمّل الطلب ده");
    expect(panel).not.toHaveTextContent("حاول تاني");
    expect(screen.queryByText(/ماقدرناش نبعت الإجابات/)).not.toBeInTheDocument();
    await waitFor(() => expect(document.activeElement).toBe(panel));
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("renders an English question with dir=auto inside the RTL page", async () => {
    getDesignRun.mockResolvedValue(apiResult({
      id: "run-en",
      status: "needs_input",
      questions: [{ id: "q1", text: "Who is the target audience?", about: "audience" }],
    }, 200));
    render(<QuestionsWizard requestId="run-en" />);

    const heading = await screen.findByRole("heading", { level: 2, name: "Who is the target audience?" });
    expect(heading).toHaveAttribute("dir", "auto");
    // The page takes its direction from <html dir> (P0-i18n), not from a dir of its own.
    expect(heading.closest("main")).not.toHaveAttribute("dir");
    expect(screen.getByText("الجمهور")).toHaveAttribute("dir", "auto");
  });
});

