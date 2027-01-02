import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { getDesignRun, createRun, getRun, downloadRunZip, router } = vi.hoisted(() => ({
  getDesignRun: vi.fn(),
  createRun: vi.fn(),
  getRun: vi.fn(),
  downloadRunZip: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/design-runs", () => ({ designRunsApi: () => ({ get: getDesignRun }) }));
vi.mock("@/lib/api/runs", () => ({
  runsApi: () => ({ create: createRun, get: getRun }),
  downloadRunZip,
}));

import SkillResultView from "@/app/skills/jobs/[jobId]/result/result-view";

function result<T>(data: T, status = 200) {
  return { data, error: undefined, response: { ok: true, status } };
}

describe("skill result compilation and download", () => {
  beforeEach(() => {
    getDesignRun.mockReset();
    createRun.mockReset();
    getRun.mockReset();
    downloadRunZip.mockReset();
    router.replace.mockReset();
    window.sessionStorage.clear();
    window.sessionStorage.setItem("skillforge_design_targets:design-1", '["claude_code"]');
    getDesignRun.mockResolvedValue(result({
      id: "design-1",
      project_id: "project-1",
      status: "completed",
      spec_version_id: "spec-1",
    }));
    createRun.mockResolvedValue(result({ id: "compile-1", status: "completed" }, 201));
    getRun.mockResolvedValue(result({ id: "compile-1", status: "completed" }));
  });

  it("creates a compilation run for the real spec and downloads its ZIP", async () => {
    render(<SkillResultView jobId="design-1" />);

    const download = await screen.findByRole("button", { name: "تنزيل حزمة Claude Code بصيغة ZIP" });
    await waitFor(() => expect(download).toBeEnabled());
    expect(createRun).toHaveBeenCalledWith({
      project_id: "project-1",
      spec_version_id: "spec-1",
      target_platform: "claude_code",
    }, expect.any(AbortSignal));

    fireEvent.click(download);
    await waitFor(() => expect(downloadRunZip).toHaveBeenCalledWith("compile-1"));
  });

  it("shows the failed state, not the ready one, when the design run cannot be loaded", async () => {
    getDesignRun.mockResolvedValue({ data: undefined, error: { detail: "Not found" }, response: { ok: false, status: 404 } });
    render(<SkillResultView jobId="design-1" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("ماقدرناش نحمّل نتيجة إنشاء المهارة.");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("ماقدرناش نجهّز الحزم");
    expect(screen.queryByText("الحزم جاهزة")).not.toBeInTheDocument();
    expect(createRun).not.toHaveBeenCalled();
  });

  it("shows the block panel when POST /runs refuses the spec", async () => {
    createRun.mockResolvedValue({
      data: undefined,
      error: { detail: { code: "spec_injection", message: "English message", issues: [] } },
      response: { ok: false, status: 422 },
    });
    render(<SkillResultView jobId="design-1" />);

    const panel = await screen.findByTestId("safety-block-panel");
    expect(panel).toHaveTextContent("ماقدرناش نجهّز المهارة دي");
    expect(panel).toHaveTextContent("نص مش مقبول");
    expect(screen.queryByText(/English message/)).not.toBeInTheDocument();
    expect(getRun).not.toHaveBeenCalled();
  });

  it("shows Arabic text, not the English Error message, when the download fails", async () => {
    const { ApiRequestError } = await import("@/lib/api/errors");
    downloadRunZip.mockRejectedValue(new ApiRequestError("Package download failed (503)", 503));
    render(<SkillResultView jobId="design-1" />);

    const download = await screen.findByRole("button", { name: "تنزيل حزمة Claude Code بصيغة ZIP" });
    await waitFor(() => expect(download).toBeEnabled());
    fireEvent.click(download);

    expect(await screen.findByRole("alert")).toHaveTextContent("ماقدرناش ننزّل الحزمة. الخدمة مش متاحة دلوقتي.");
    expect(screen.queryByText(/Package download failed/)).not.toBeInTheDocument();
  });

  it("sends the user to sign in when the download returns 401", async () => {
    const { ApiRequestError } = await import("@/lib/api/errors");
    downloadRunZip.mockRejectedValue(new ApiRequestError("Package download failed (401)", 401));
    render(<SkillResultView jobId="design-1" />);

    const download = await screen.findByRole("button", { name: "تنزيل حزمة Claude Code بصيغة ZIP" });
    await waitFor(() => expect(download).toBeEnabled());
    fireEvent.click(download);
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
  });

  it("compiles the spec version saved on the review page, and links to review, preview and install", async () => {
    window.sessionStorage.setItem("skillforge_reviewed_spec_version:design-1", "spec-2");
    render(<SkillResultView jobId="design-1" />);

    const download = await screen.findByRole("button", { name: "تنزيل حزمة Claude Code بصيغة ZIP" });
    await waitFor(() => expect(download).toBeEnabled());
    expect(createRun).toHaveBeenCalledWith(
      expect.objectContaining({ spec_version_id: "spec-2" }),
      expect.any(AbortSignal),
    );
    expect(screen.getByRole("link", { name: "مراجعة المواصفات" })).toHaveAttribute("href", "/skills/design-1/review");
    expect(screen.getByRole("link", { name: "معاينة الملفات" })).toHaveAttribute("href", "/skills/compile-1/preview");
    expect(screen.getByRole("link", { name: "تعليمات التثبيت" })).toHaveAttribute("href", "/skills/compile-1/install");
  });
  it("shows a failure state when one of multiple platform packages fails", async () => {
    window.sessionStorage.setItem(
      "skillforge_design_targets:design-1",
      '["claude_code","codex"]',
    );
    createRun
      .mockResolvedValueOnce(result({ id: "compile-1", status: "completed" }, 201))
      .mockResolvedValueOnce(result({ id: "compile-2", status: "failed" }, 201));
    getRun
      .mockResolvedValueOnce(result({ id: "compile-1", status: "completed" }))
      .mockResolvedValueOnce(result({ id: "compile-2", status: "failed" }));

    render(<SkillResultView jobId="design-1" />);

    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(
      "ماقدرناش نجهّز الحزم",
    );
    expect(screen.getByText("جاهزة للتنزيل")).toBeInTheDocument();
    expect(screen.getByText("تعذر تجهيزها")).toBeInTheDocument();
    expect(screen.queryByText("الحزم جاهزة")).not.toBeInTheDocument();
  });

});
