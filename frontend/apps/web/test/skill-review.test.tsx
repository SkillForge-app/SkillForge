import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { getDesignRun, listVersions, validate, createVersion, router } = vi.hoisted(() => ({
  getDesignRun: vi.fn(),
  listVersions: vi.fn(),
  validate: vi.fn(),
  createVersion: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/design-runs", () => ({ designRunsApi: () => ({ get: getDesignRun }) }));
vi.mock("@/lib/api/specs", () => ({
  specsApi: () => ({ listVersions, validate, createVersion }),
}));

import SkillReviewPage from "@/app/skills/[skillId]/review/review-page";

function ok<T>(data: T, status = 200) {
  return { data, error: undefined, response: { ok: true, status } };
}
function failed(status: number, detail: unknown = "English detail") {
  return { data: undefined, error: { detail }, response: { ok: false, status } };
}
function version(id: string, title: string, versionNumber = 1) {
  return {
    id,
    project_id: "project-1",
    version_number: versionNumber,
    created_at: "2026-01-01T00:00:00Z",
    spec_data: { spec_version: "0.2", skill: { title } },
  };
}

describe("SkillSpec review page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    getDesignRun.mockResolvedValue(
      ok({
        id: "design-1",
        project_id: "project-1",
        status: "completed",
        spec_version_id: "spec-1",
      }),
    );
    listVersions.mockResolvedValue(ok([version("spec-1", "Demo skill")]));
  });

  it("shows a loading state until the spec arrives", async () => {
    getDesignRun.mockReturnValue(new Promise(() => {}));
    render(<SkillReviewPage skillId="design-1" />);

    expect(screen.getByRole("status")).toHaveTextContent("جارٍ تحميل مواصفات المهارة");
    expect(screen.getByRole("region", { name: "راجع مواصفات المهارة" })).toHaveAttribute(
      "aria-busy",
      "true",
    );
  });

  it("loads the run's spec version into the form", async () => {
    render(<SkillReviewPage skillId="design-1" />);

    expect(await screen.findByDisplayValue("Demo skill")).toBeInTheDocument();
    expect(listVersions).toHaveBeenCalledWith("project-1", expect.any(AbortSignal));
  });

  it("shows the version saved here last after a reload", async () => {
    window.sessionStorage.setItem("skillforge_reviewed_spec_version:design-1", "spec-2");
    listVersions.mockResolvedValue(
      ok([version("spec-1", "Demo skill"), version("spec-2", "Edited skill", 2)]),
    );
    render(<SkillReviewPage skillId="design-1" />);

    expect(await screen.findByDisplayValue("Edited skill")).toBeInTheDocument();
  });

  it("aborts the versions request when the page unmounts", async () => {
    let signal: AbortSignal | undefined;
    listVersions.mockImplementation((_projectId: string, received: AbortSignal) => {
      signal = received;
      return new Promise(() => {});
    });
    const { unmount } = render(<SkillReviewPage skillId="design-1" />);

    await waitFor(() => expect(signal).toBeDefined());
    unmount();
    expect(signal?.aborted).toBe(true);
  });

  it("says when the request has no spec yet (empty state)", async () => {
    getDesignRun.mockResolvedValue(
      ok({ id: "design-1", project_id: "project-1", status: "running", spec_version_id: null }),
    );
    render(<SkillReviewPage skillId="design-1" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("الطلب لسه ما طلّعش مواصفات");
    expect(listVersions).not.toHaveBeenCalled();
  });

  it("sends the user to sign in on 401", async () => {
    window.sessionStorage.setItem("skillforge_access_token", "token");
    getDesignRun.mockResolvedValue(failed(401));
    render(<SkillReviewPage skillId="design-1" />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
    expect(window.sessionStorage.getItem("skillforge_access_token")).toBeNull();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    [404, "مش لاقيين الطلب ده"],
    [500, "حاول تاني."],
    [503, "الخدمة مش متاحة دلوقتي"],
  ])("shows Arabic text, not the Backend detail, on %i", async (status, expected) => {
    getDesignRun.mockResolvedValue(failed(status));
    render(<SkillReviewPage skillId="design-1" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نحمّل مواصفات المهارة.");
    expect(alert).toHaveTextContent(expected);
    expect(alert).not.toHaveTextContent("English detail");
  });

  it("shows the network text, not 'Failed to fetch', when fetch rejects", async () => {
    getDesignRun.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<SkillReviewPage skillId="design-1" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة");
    expect(alert).not.toHaveTextContent("Failed to fetch");
  });

  it("validates, saves a version and forgets packages built from the old one", async () => {
    window.sessionStorage.setItem(
      "skillforge_compilation_runs:design-1",
      JSON.stringify({ claude_code: "compile-old" }),
    );
    validate.mockResolvedValue(ok({ valid: true, errors: [], warnings: [] }));
    createVersion.mockResolvedValue(ok(version("spec-2", "Edited skill", 2), 201));
    render(<SkillReviewPage skillId="design-1" />);

    fireEvent.change(await screen.findByDisplayValue("Demo skill"), {
      target: { value: "Edited skill" },
    });
    fireEvent.click(screen.getByRole("button", { name: "تحقّق من المواصفات" }));
    expect(await screen.findByText("المواصفات سليمة وجاهزة للحفظ.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "احفظ نسخة جديدة" }));
    expect(await screen.findByText("تم حفظ النسخة رقم 2.")).toBeInTheDocument();
    expect(createVersion).toHaveBeenCalledWith(
      "project-1",
      expect.objectContaining({ skill: expect.objectContaining({ title: "Edited skill" }) }),
      expect.any(AbortSignal),
    );
    expect(window.sessionStorage.getItem("skillforge_reviewed_spec_version:design-1")).toBe(
      "spec-2",
    );
    expect(window.sessionStorage.getItem("skillforge_compilation_runs:design-1")).toBeNull();
  });

  it("shows catalogue text when validation fails with 5xx", async () => {
    validate.mockResolvedValue(failed(502));
    render(<SkillReviewPage skillId="design-1" />);

    fireEvent.change(await screen.findByDisplayValue("Demo skill"), {
      target: { value: "Edited skill" },
    });
    fireEvent.click(screen.getByRole("button", { name: "تحقّق من المواصفات" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نتحقق من المواصفات.");
    expect(alert).not.toHaveTextContent("English detail");
  });
});
