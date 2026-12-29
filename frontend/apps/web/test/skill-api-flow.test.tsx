import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { createProject, createDesignRun, getDesignRun, answerDesignRun, router } = vi.hoisted(() => ({
  createProject: vi.fn(),
  createDesignRun: vi.fn(),
  getDesignRun: vi.fn(),
  answerDesignRun: vi.fn(),
  router: { push: vi.fn(), replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/projects", () => ({ projectsApi: () => ({ create: createProject }) }));
vi.mock("@/lib/api/design-runs", () => ({
  designRunsApi: () => ({ create: createDesignRun, get: getDesignRun, answer: answerDesignRun }),
}));

import NewSkillPage from "@/app/skills/new/page";
import Home from "@/app/page";
import QuestionsWizard from "@/app/skills/requests/[requestId]/questions/questions-wizard";

function apiResult<T>(data: T, status = 201) {
  return { data, error: undefined, response: { ok: true, status } };
}

describe("skill creation API flow", () => {
  beforeEach(() => {
    createProject.mockReset();
    createDesignRun.mockReset();
    getDesignRun.mockReset();
    answerDesignRun.mockReset();
    router.push.mockReset();
    router.replace.mockReset();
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

