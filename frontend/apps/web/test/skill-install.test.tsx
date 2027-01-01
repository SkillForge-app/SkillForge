import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiRequestError } from "@/lib/api/errors";

const { installation, downloadRunZip, router } = vi.hoisted(() => ({
  installation: vi.fn(),
  downloadRunZip: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
// runs.installation is GET /api/v1/runs/{run_id}/installation.
vi.mock("@/lib/api/runs", () => ({ runsApi: () => ({ installation }), downloadRunZip }));

import InstallPage from "@/app/skills/[skillId]/install/install-page";

function ok<T>(data: T) {
  return { data, error: undefined, response: { ok: true, status: 200 } };
}
function failed(status: number) {
  return { data: undefined, error: { detail: "English detail" }, response: { ok: false, status } };
}
const guide = {
  compilation_id: "compile-1",
  target_platform: "claude_code",
  destination_path: ".claude/skills/demo-skill",
  command: null,
  steps: ["Unzip the package into the folder.", "Restart Claude Code."],
};

describe("installation page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    installation.mockResolvedValue(ok(guide));
  });

  it("shows a loading state until the guide arrives", () => {
    installation.mockReturnValue(new Promise(() => {}));
    render(<InstallPage skillId="compile-1" />);

    expect(screen.getByRole("status")).toHaveTextContent("جارٍ تحميل التعليمات");
    expect(screen.getByRole("main")).toHaveAttribute("aria-busy", "true");
  });

  it("shows the path and the Backend's steps, each with its own direction", async () => {
    render(<InstallPage skillId="compile-1" />);

    expect(await screen.findByText(".claude/skills/demo-skill")).toBeInTheDocument();
    expect(installation).toHaveBeenCalledWith("compile-1", expect.any(AbortSignal));
    expect(screen.getByText("Unzip the package into the folder.")).toHaveAttribute("dir", "auto");
    expect(screen.getByText("Restart Claude Code.")).toHaveAttribute("dir", "auto");
    expect(screen.getByText("تعليمات التثبيت لـ Claude Code.")).toBeInTheDocument();
  });

  it("shows the empty states when there is no path and no steps", async () => {
    installation.mockResolvedValue(ok({ ...guide, destination_path: null, steps: [] }));
    render(<InstallPage skillId="compile-1" />);

    expect(await screen.findByText("لا توجد خطوات إضافية لهذه الحزمة.")).toBeInTheDocument();
    expect(screen.getByText("مفيش مسار تثبيت محدد للمنصة دي.")).toBeInTheDocument();
  });

  it("sends the user to sign in on 401", async () => {
    installation.mockResolvedValue(failed(401));
    render(<InstallPage skillId="compile-1" />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
  });

  it.each([
    [404, "مش لاقيين الحزمة دي"],
    [409, "فالتعليمات مش متاحة دلوقتي"],
    [500, "حاول تاني."],
  ])("shows Arabic text, not the Backend detail, on %i", async (status, expected) => {
    installation.mockResolvedValue(failed(status));
    render(<InstallPage skillId="compile-1" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نحمّل تعليمات التثبيت.");
    expect(alert).toHaveTextContent(expected);
    expect(alert).not.toHaveTextContent("English detail");
  });

  it("shows the network text, not 'Failed to fetch', when fetch rejects", async () => {
    installation.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<InstallPage skillId="compile-1" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة");
    expect(alert).not.toHaveTextContent("Failed to fetch");
  });

  it("detects a 401 download by its status, not its message text", async () => {
    downloadRunZip.mockRejectedValue(new ApiRequestError("Session ended", 401));
    render(<InstallPage skillId="compile-1" />);

    fireEvent.click(await screen.findByRole("button", { name: "تنزيل الحزمة" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
  });
});
