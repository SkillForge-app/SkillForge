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

    const download = await screen.findByRole("button", { name: "ØªÙ†Ø²ÙŠÙ„ Ø­Ø²Ù…Ø© Claude Code Ø¨ØµÙŠØºØ© ZIP" });
    await waitFor(() => expect(download).toBeEnabled());
    expect(createRun).toHaveBeenCalledWith({
      project_id: "project-1",
      spec_version_id: "spec-1",
      target_platform: "claude_code",
    }, expect.any(AbortSignal));

    fireEvent.click(download);
    await waitFor(() => expect(downloadRunZip).toHaveBeenCalledWith("compile-1"));
  });
});

