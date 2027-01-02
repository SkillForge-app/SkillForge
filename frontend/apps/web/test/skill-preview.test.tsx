import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiRequestError } from "@/lib/api/errors";

const { preview, downloadRunZip, router } = vi.hoisted(() => ({
  preview: vi.fn(),
  downloadRunZip: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
// runs.preview is GET /api/v1/runs/{run_id}/files.
vi.mock("@/lib/api/runs", () => ({ runsApi: () => ({ preview }), downloadRunZip }));

import SkillPackagePreview from "@/app/skills/[skillId]/preview/preview-page";

function ok<T>(data: T) {
  return { data, error: undefined, response: { ok: true, status: 200 } };
}
function failed(status: number) {
  return { data: undefined, error: { detail: "English detail" }, response: { ok: false, status } };
}
const files = {
  compilation_id: "compile-1",
  target_platform: "claude_code",
  checksum: "abc123",
  file_count: 2,
  files: [
    { path: "SKILL.md", size_bytes: 12, checksum: "c1", content: "# Demo skill" },
    { path: "scripts/run.py", size_bytes: 20, checksum: "c2", content: null },
  ],
};

describe("package preview page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    preview.mockResolvedValue(ok(files));
  });

  it("shows a loading state until the files arrive", () => {
    preview.mockReturnValue(new Promise(() => {}));
    render(<SkillPackagePreview skillId="compile-1" />);

    expect(screen.getByRole("status")).toHaveTextContent("جارٍ تحميل ملفات الحزمة");
    expect(screen.getByRole("main")).toHaveAttribute("aria-busy", "true");
  });

  it("lists the files from GET /runs/{id}/files and shows the selected one", async () => {
    render(<SkillPackagePreview skillId="compile-1" />);

    expect(await screen.findByText("# Demo skill")).toBeInTheDocument();
    expect(preview).toHaveBeenCalledWith("compile-1", expect.any(AbortSignal));
    expect(screen.getByText("2 ملفات · Claude Code")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "scripts/run.py" }));
    expect(screen.getByText(/غير متاح للمعاينة/)).toBeInTheDocument();
  });

  it("shows the empty state for a package with no files", async () => {
    preview.mockResolvedValue(ok({ ...files, file_count: 0, files: [] }));
    render(<SkillPackagePreview skillId="compile-1" />);

    expect(await screen.findByText("الحزمة لا تحتوي ملفات للمعاينة.")).toBeInTheDocument();
  });

  it("links back to the result page of the design run that built it", async () => {
    window.sessionStorage.setItem(
      "skillforge_compilation_runs:design-1",
      JSON.stringify({ claude_code: "compile-1" }),
    );
    render(<SkillPackagePreview skillId="compile-1" />);

    expect(await screen.findByRole("link", { name: "العودة للنتيجة" })).toHaveAttribute(
      "href",
      "/skills/jobs/design-1/result",
    );
  });

  it("links to My Skills when this tab does not know the design run", async () => {
    render(<SkillPackagePreview skillId="compile-1" />);

    expect(await screen.findByRole("link", { name: "مهاراتي" })).toHaveAttribute(
      "href",
      "/my/skills",
    );
  });

  it("sends the user to sign in on 401", async () => {
    preview.mockResolvedValue(failed(401));
    render(<SkillPackagePreview skillId="compile-1" />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
  });

  it.each([
    [404, "مش لاقيين الحزمة دي"],
    [409, "الحزمة لسه بتتجهّز"],
    [500, "حاول تاني."],
  ])("shows Arabic text, not the Backend detail, on %i", async (status, expected) => {
    preview.mockResolvedValue(failed(status));
    render(<SkillPackagePreview skillId="compile-1" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نحمّل ملفات الحزمة.");
    expect(alert).toHaveTextContent(expected);
    expect(alert).not.toHaveTextContent("English detail");
  });

  it("shows the network text, not 'Failed to fetch', when fetch rejects", async () => {
    preview.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<SkillPackagePreview skillId="compile-1" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة");
    expect(alert).not.toHaveTextContent("Failed to fetch");
  });

  it("detects a 401 download by its status, not its message text", async () => {
    downloadRunZip.mockRejectedValue(new ApiRequestError("Session ended", 401));
    render(<SkillPackagePreview skillId="compile-1" />);

    fireEvent.click(await screen.findByRole("button", { name: "تنزيل ZIP" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
  });

  it("shows the download text from the catalogue when the download fails", async () => {
    downloadRunZip.mockRejectedValue(new ApiRequestError("Package download failed (500)", 500));
    render(<SkillPackagePreview skillId="compile-1" />);

    fireEvent.click(await screen.findByRole("button", { name: "تنزيل ZIP" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش ننزّل الحزمة.");
    expect(alert).not.toHaveTextContent("Package download failed");
  });
});
