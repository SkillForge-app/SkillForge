// P0-6: the library match step. The match page appears only with real candidates; with none,
// or when the gap check is unavailable (503) or unusable (409), the run continues as a new skill.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { getRun, gapCheck, decide, router } = vi.hoisted(() => ({
  getRun: vi.fn(),
  gapCheck: vi.fn(),
  decide: vi.fn(),
  router: { push: vi.fn(), replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/design-runs", () => ({
  designRunsApi: () => ({ get: getRun, gapCheck, decide }),
}));

import JobProgressPage from "@/app/skills/jobs/[jobId]/progress-page";
import MatchPage from "@/app/skills/requests/[requestId]/match/match-page";
import { designRunsApi, type GapCheck } from "@/lib/api/design-runs";
import { realCandidates, resolveGapCheck } from "@/lib/gap-check";

function ok<T>(data: T, status = 200) {
  return { data, error: undefined, response: { ok: true, status } };
}
function failed(status: number, detail: unknown = "English detail") {
  return { data: undefined, error: { detail }, response: { ok: false, status } };
}

function run(status: string) {
  return {
    id: "run-1",
    project_id: "project-1",
    status,
    step: "design",
    progress: [],
    questions: [],
    user_message: null,
    error_code: null,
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
  targets: ["claude", "codex"],
};

function match(score: number, id = "1") {
  return {
    skill_id: `skill-${id}`,
    version_id: `version-${id}`,
    version_number: 3,
    score,
    skill: {
      id: `registry:skill-${id}/version-${id}`,
      name: "review-nda",
      title: `NDA reviewer ${id}`,
      description: "Reviews NDAs.",
      kind: "task",
      domain: "legal/contracts",
    },
    spec,
  };
}

function gap(verdict: GapCheck["verdict"], matches: ReturnType<typeof match>[]): GapCheck {
  return {
    verdict,
    matches,
    exists_threshold: 0.8,
    similar_threshold: 0.6,
    model: "embed",
    settings_version: "v1",
  };
}

let info: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  window.sessionStorage.setItem("skillforge_access_token", "token");
  info = vi.spyOn(console, "info").mockImplementation(() => undefined);
  decide.mockResolvedValue(ok(run("queued"), 202));
});

afterEach(() => {
  info.mockRestore();
});

describe("realCandidates", () => {
  it("offers nothing for a 'new' verdict, even with the weak top-k the check always returns", () => {
    expect(realCandidates(gap("new", [match(0.4)]))).toEqual([]);
    expect(realCandidates(gap("new", []))).toEqual([]);
  });

  it("offers the matches at or above the 'similar' threshold", () => {
    const result = gap("similar", [match(0.7, "a"), match(0.6, "b"), match(0.5, "c")]);
    expect(realCandidates(result).map((item) => item.skill_id)).toEqual(["skill-a", "skill-b"]);
  });
});

describe("resolveGapCheck", () => {
  const api = designRunsApi({} as never);

  it("no matches: posts 'generate' at once and logs it with console.info only", async () => {
    gapCheck.mockResolvedValue(ok(gap("new", [])));

    const outcome = await resolveGapCheck(api, "run-1");

    expect(decide).toHaveBeenCalledWith("run-1", { action: "generate" });
    expect(outcome).toEqual({ kind: "generated", run: run("queued") });
    expect(info).toHaveBeenCalledOnce();
    expect(String(info.mock.calls[0]![0])).toContain("continuing with a new skill");
  });

  it.each([
    [503, "unavailable, fake mode included"],
    [409, "stale: a matched skill was taken down"],
  ])("%s (%s): posts 'generate' at once", async (status) => {
    gapCheck.mockResolvedValue(failed(status));

    const outcome = await resolveGapCheck(api, "run-1");

    expect(decide).toHaveBeenCalledWith("run-1", { action: "generate" });
    expect(outcome.kind).toBe("generated");
  });

  it("real candidates: returns them and decides nothing", async () => {
    gapCheck.mockResolvedValue(ok(gap("exists", [match(0.9)])));

    const outcome = await resolveGapCheck(api, "run-1");

    expect(outcome.kind).toBe("candidates");
    expect(decide).not.toHaveBeenCalled();
  });

  it("an already decided run (409 on the decision) is followed, not shown as an error", async () => {
    gapCheck.mockResolvedValue(ok(gap("new", [])));
    decide.mockResolvedValue(failed(409, "Run is not awaiting a decision"));

    expect(await resolveGapCheck(api, "run-1")).toEqual({ kind: "generated", run: null });
  });

  it("any other failure is an error, and nothing is decided", async () => {
    gapCheck.mockResolvedValue(failed(500));

    const outcome = await resolveGapCheck(api, "run-1");

    expect(outcome.kind).toBe("error");
    expect(decide).not.toHaveBeenCalled();
  });
});

describe("job page in awaiting_decision", () => {
  it("no matches: generates with no click, no match page and no 'not available' screen", async () => {
    getRun
      .mockResolvedValueOnce(ok(run("awaiting_decision")))
      .mockResolvedValue(ok(run("completed")));
    gapCheck.mockResolvedValue(ok(gap("new", [])));
    render(<JobProgressPage jobId="run-1" />);

    await waitFor(() => expect(decide).toHaveBeenCalledWith("run-1", { action: "generate" }));
    expect(await screen.findByRole("link", { name: /عرض النتيجة/ })).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalledWith(expect.stringContaining("/match"));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("503: generates with no click", async () => {
    getRun
      .mockResolvedValueOnce(ok(run("awaiting_decision")))
      .mockResolvedValue(ok(run("completed")));
    gapCheck.mockResolvedValue(failed(503, "Gap check unavailable"));
    render(<JobProgressPage jobId="run-1" />);

    await waitFor(() => expect(decide).toHaveBeenCalledWith("run-1", { action: "generate" }));
    await waitFor(() => expect(getRun).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/Gap check unavailable/)).toBeNull();
  });

  it("real candidates: opens the match page", async () => {
    getRun.mockResolvedValue(ok(run("awaiting_decision")));
    gapCheck.mockResolvedValue(ok(gap("similar", [match(0.7)])));
    render(<JobProgressPage jobId="run-1" />);

    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/skills/requests/run-1/match"),
    );
    expect(decide).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "بندوّر في المكتبة على مهارة مشابهة",
    );
  });

  it("a failed check shows Arabic text and a retry, never the Backend detail", async () => {
    getRun.mockResolvedValue(ok(run("awaiting_decision")));
    gapCheck.mockResolvedValueOnce(failed(500)).mockResolvedValue(ok(gap("exists", [match(0.9)])));
    render(<JobProgressPage jobId="run-1" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش ندوّر في المكتبة على مهارة مشابهة.");
    expect(alert).not.toHaveTextContent("English detail");
    fireEvent.click(screen.getByRole("button", { name: "حاول تاني" }));
    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/skills/requests/run-1/match"),
    );
  });
});

describe("match page", () => {
  beforeEach(() => {
    getRun.mockResolvedValue(ok(run("awaiting_decision")));
  });

  it("shows the real candidates with their similarity and platforms", async () => {
    gapCheck.mockResolvedValue(
      ok(gap("similar", [match(0.92, "a"), match(0.7, "b"), match(0.3, "c")])),
    );
    render(<MatchPage requestId="run-1" />);

    expect(await screen.findByRole("heading", { name: "NDA reviewer a" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "NDA reviewer b" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "NDA reviewer c" })).toBeNull();
    expect(screen.getByText("لقينا كذا مهارة ممكن تناسبك")).toBeInTheDocument();
    expect(screen.getAllByText("Claude Code")).toHaveLength(2);
    expect(screen.getByText(/تشابه ٩٢/)).toBeInTheDocument();
    expect(screen.queryByText(/معاينة/)).toBeNull();
    expect(decide).not.toHaveBeenCalled();
  });

  it("reuse: posts use_existing for that version, then opens the library skill", async () => {
    gapCheck.mockResolvedValue(ok(gap("exists", [match(0.9)])));
    decide.mockResolvedValue(ok(run("completed"), 202));
    render(<MatchPage requestId="run-1" />);

    fireEvent.click(await screen.findByRole("button", { name: /استخدم المهارة دي/ }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/library/skill-1"));
    expect(decide).toHaveBeenCalledWith("run-1", {
      action: "use_existing",
      skill_id: "skill-1",
      version_id: "version-1",
    });
  });

  it("customize: posts the spec with the edited name and description, then opens the result", async () => {
    gapCheck.mockResolvedValue(ok(gap("exists", [match(0.9)])));
    decide.mockResolvedValue(ok(run("completed"), 202));
    render(<MatchPage requestId="run-1" />);

    fireEvent.click(await screen.findByRole("button", { name: /خصّصها/ }));
    fireEvent.change(screen.getByLabelText("الاسم"), { target: { value: "مراجع عقود" } });
    fireEvent.change(screen.getByLabelText("الوصف"), { target: { value: "يراجع عقود السرية." } });
    fireEvent.click(screen.getByRole("button", { name: /احفظ واستخدم النسخة دي/ }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/skills/jobs/run-1/result"));
    expect(decide).toHaveBeenCalledWith("run-1", {
      action: "customize",
      skill_id: "skill-1",
      version_id: "version-1",
      spec: {
        ...spec,
        skill: { ...spec.skill, title: "مراجع عقود", summary: "يراجع عقود السرية." },
      },
    });
  });

  it("customize: an empty name is refused before any request", async () => {
    gapCheck.mockResolvedValue(ok(gap("exists", [match(0.9)])));
    render(<MatchPage requestId="run-1" />);

    fireEvent.click(await screen.findByRole("button", { name: /خصّصها/ }));
    fireEvent.change(screen.getByLabelText("الاسم"), { target: { value: "  " } });
    fireEvent.click(screen.getByRole("button", { name: /احفظ واستخدم النسخة دي/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("الاسم والوصف مطلوبين.");
    expect(decide).not.toHaveBeenCalled();
  });

  it("create new: posts generate and opens the job page", async () => {
    gapCheck.mockResolvedValue(ok(gap("exists", [match(0.9)])));
    render(<MatchPage requestId="run-1" />);

    fireEvent.click(await screen.findByRole("button", { name: /إنشاء مهارة جديدة/ }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/skills/jobs/run-1"));
    expect(decide).toHaveBeenCalledWith("run-1", { action: "generate" });
  });

  it("409 on reuse (already decided, or the skill is gone): Arabic text, no navigation", async () => {
    gapCheck.mockResolvedValue(ok(gap("exists", [match(0.9)])));
    decide.mockResolvedValue(failed(409, "Selected version is no longer available"));
    render(<MatchPage requestId="run-1" />);

    fireEvent.click(await screen.findByRole("button", { name: /استخدم المهارة دي/ }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نسجّل اختيارك.");
    expect(alert).toHaveTextContent("الطلب ده اتحدد اختياره خلاص");
    expect(alert).not.toHaveTextContent("no longer available");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("opened directly with no matches: generates and goes to the job page, no extra click", async () => {
    gapCheck.mockResolvedValue(ok(gap("new", [])));
    render(<MatchPage requestId="run-1" />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/skills/jobs/run-1"));
    expect(decide).toHaveBeenCalledWith("run-1", { action: "generate" });
  });

  it("opened for a run that is not awaiting a decision: follows its job page", async () => {
    getRun.mockResolvedValue(ok(run("running")));
    render(<MatchPage requestId="run-1" />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/skills/jobs/run-1"));
    expect(gapCheck).not.toHaveBeenCalled();
    expect(decide).not.toHaveBeenCalled();
  });
});
