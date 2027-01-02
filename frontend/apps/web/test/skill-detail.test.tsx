import { fireEvent, render, screen, waitFor } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { get, listVersions, ratingSummary, downloadRegistryPackage, router } = vi.hoisted(() => ({
  get: vi.fn(),
  listVersions: vi.fn(),
  ratingSummary: vi.fn(),
  downloadRegistryPackage: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/registry", () => ({
  registryApi: () => ({ get, listVersions, ratingSummary }),
  downloadRegistryPackage,
}));

import SkillDetailPage from "@/app/library/[skillId]/skill-detail-page";
import { ApiRequestError } from "@/lib/api/errors";
import { safeHttpUrl } from "@/lib/safe-url";

function ok<T>(data: T) {
  return { data, error: undefined, response: { ok: true, status: 200 } };
}
function failed(status: number) {
  return { data: undefined, error: { detail: "English detail" }, response: { ok: false, status } };
}
const skill = {
  id: "demo",
  user_id: "user-1",
  name: "demo-skill",
  description: "Skill summary",
  is_public: true,
  created_at: "2026-01-01T00:00:00Z",
};
function version(sources: unknown[] = [], targets: unknown[] = ["claude_code", "codex"]) {
  return {
    id: "version-1",
    skill_id: "demo",
    version_number: 1,
    created_at: "2026-01-01T00:00:00Z",
    spec_data: {
      skill: {
        title: "Demo skill",
        summary: "Reviews pull requests.",
        domain: "technology/testing",
      },
      targets,
      sources,
    },
  };
}

describe("skill detail page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    get.mockResolvedValue(ok(skill));
    listVersions.mockResolvedValue(ok([version()]));
    ratingSummary.mockResolvedValue(
      ok({ skill_version_id: "version-1", rating_count: 3, average_score: 4.5 }),
    );
  });

  it("shows a loading state until the skill arrives", () => {
    get.mockReturnValue(new Promise(() => {}));
    render(<SkillDetailPage skillId="demo" />);

    expect(screen.getByRole("status")).toHaveTextContent("جارٍ تحميل تفاصيل المهارة");
  });

  it("shows the latest version's title, summary and platforms, each English text in its own direction", async () => {
    render(<SkillDetailPage skillId="demo" />);

    const title = await screen.findByRole("heading", { level: 1, name: "Demo skill" });
    expect(title).toHaveAttribute("dir", "auto");
    expect(screen.getAllByText("Reviews pull requests.")[0]).toHaveAttribute("dir", "auto");
    expect(screen.getByLabelText("المنصات المتاحة")).toHaveTextContent("Claude Code");
    expect(screen.getByLabelText("المنصات المتاحة")).toHaveTextContent("Codex");

    fireEvent.click(screen.getByRole("tab", { name: "التقييمات" }));
    expect(screen.getByText("4.5 / 5")).toBeInTheDocument();
    expect(screen.getByText("3 تقييمات")).toBeInTheDocument();
  });

  it("shows the empty states for a skill with no versions", async () => {
    listVersions.mockResolvedValue(ok([]));
    render(<SkillDetailPage skillId="demo" />);

    await screen.findByRole("heading", { level: 1, name: "demo-skill" });
    fireEvent.click(screen.getByRole("tab", { name: "الإصدارات" }));
    expect(screen.getByRole("heading", { name: "لا توجد إصدارات" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "المصادر" }));
    expect(screen.getByRole("heading", { name: "لا توجد مصادر" })).toBeInTheDocument();
    expect(ratingSummary).not.toHaveBeenCalled();
  });

  it("links only to http(s) sources", async () => {
    listVersions.mockResolvedValue(
      ok([
        version([
          { id: "a", title: "Docs", url: "https://example.com/docs" },
          { id: "b", title: "Bad link", url: "javascript:alert(1)" },
        ]),
      ]),
    );
    render(<SkillDetailPage skillId="demo" />);

    await screen.findByRole("heading", { level: 1, name: "Demo skill" });
    fireEvent.click(screen.getByRole("tab", { name: "المصادر" }));
    expect(screen.getByRole("link", { name: "Docs" })).toHaveAttribute(
      "href",
      "https://example.com/docs",
    );
    expect(screen.getByText("Bad link").closest("a")).toBeNull();
  });

  it("says the rating is unavailable instead of showing zero when it fails", async () => {
    ratingSummary.mockResolvedValue(failed(500));
    render(<SkillDetailPage skillId="demo" />);

    await screen.findByRole("heading", { level: 1, name: "Demo skill" });
    fireEvent.click(screen.getByRole("tab", { name: "التقييمات" }));
    expect(screen.getByText("التقييمات مش متاحة دلوقتي.")).toBeInTheDocument();
  });

  it("shows a not-found state on 404", async () => {
    get.mockResolvedValue(failed(404));
    listVersions.mockResolvedValue(failed(404));
    render(<SkillDetailPage skillId="missing" />);

    const alert = await screen.findByRole("alert");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("المهارة دي مش موجودة");
    expect(alert).toHaveTextContent("المهارة دي مش موجودة أو مش متاحة لحسابك.");
    expect(alert).not.toHaveTextContent("English detail");
    expect(screen.getByRole("link", { name: "العودة للمكتبة" })).toHaveAttribute(
      "href",
      "/library",
    );
  });

  it("shows the failed state, not not-found, on 5xx", async () => {
    get.mockResolvedValue(failed(502));
    render(<SkillDetailPage skillId="demo" />);

    const alert = await screen.findByRole("alert");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("تعذر عرض المهارة");
    expect(alert).toHaveTextContent("ماقدرناش نحمّل تفاصيل المهارة. حاول تاني.");
  });

  it("shows the network text, not 'Failed to fetch', when fetch rejects", async () => {
    get.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<SkillDetailPage skillId="demo" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة");
    expect(alert).not.toHaveTextContent("Failed to fetch");
  });

  it("downloads the current version for the first platform, then for the one picked", async () => {
    downloadRegistryPackage.mockResolvedValue(undefined);
    render(<SkillDetailPage skillId="demo" />);

    const button = await screen.findByRole("button", { name: "تنزيل الحزمة" });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() =>
      expect(downloadRegistryPackage).toHaveBeenCalledWith("demo", 1, "claude_code"),
    );

    fireEvent.change(screen.getByLabelText("منصة الحزمة"), { target: { value: "codex" } });
    fireEvent.click(screen.getByRole("button", { name: "تنزيل الحزمة" }));
    await waitFor(() =>
      expect(downloadRegistryPackage).toHaveBeenLastCalledWith("demo", 1, "codex"),
    );
  });

  it("maps the spec target 'claude' to the claude_code package, with no picker for one platform", async () => {
    downloadRegistryPackage.mockResolvedValue(undefined);
    listVersions.mockResolvedValue(ok([version([], ["claude"])]));
    render(<SkillDetailPage skillId="demo" />);

    const button = await screen.findByRole("button", { name: "تنزيل حزمة Claude Code" });
    expect(screen.queryByLabelText("منصة الحزمة")).toBeNull();
    fireEvent.click(button);
    await waitFor(() =>
      expect(downloadRegistryPackage).toHaveBeenCalledWith("demo", 1, "claude_code"),
    );
  });

  it("keeps download disabled, and says why, when the version has no package platform", async () => {
    listVersions.mockResolvedValue(ok([version([], ["unknown-platform"])]));
    render(<SkillDetailPage skillId="demo" />);

    expect(await screen.findByRole("button", { name: "تنزيل الحزمة" })).toBeDisabled();
    expect(screen.getByText("الإصدار ده مالوش منصة نقدر نجهّز لها حزمة.")).toBeInTheDocument();
  });

  it("keeps download disabled when there is no published version", async () => {
    listVersions.mockResolvedValue(ok([]));
    render(<SkillDetailPage skillId="demo" />);

    await screen.findByRole("heading", { level: 1, name: "demo-skill" });
    expect(screen.getByRole("button", { name: "تنزيل الحزمة" })).toBeDisabled();
  });

  it.each([
    [401, "لازم تسجّل الدخول عشان تنزّل الحزمة."],
    [404, "مش لاقيين الإصدار ده أو حزمة المنصة دي."],
    [409, "المهارة دي تحت المراجعة أو حزمتها مش متاحة دلوقتي، فالتنزيل متوقف."],
    [410, "الحزمة دي اتمسحت حسب سياسة الاحتفاظ بالملفات، ومش هتكون متاحة تاني."],
    [422, "رقم الإصدار أو المنصة مش صالحين. حدّث الصفحة واختار منصة من القائمة."],
  ])(
    "shows the Arabic text for a %s download failure, never the Backend detail",
    async (status, hint) => {
      window.sessionStorage.setItem("skillforge_access_token", "token");
      downloadRegistryPackage.mockRejectedValue(
        new ApiRequestError("Registry package download failed", status, {
          detail: "English detail",
        }),
      );
      render(<SkillDetailPage skillId="demo" />);

      fireEvent.click(await screen.findByRole("button", { name: "تنزيل الحزمة" }));
      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent("ماقدرناش ننزّل حزمة Claude Code.");
      expect(alert).toHaveTextContent(hint);
      expect(alert).not.toHaveTextContent("English detail");
      expect(alert).not.toHaveTextContent("Registry package download failed");
      const signIn = screen.queryByRole("link", { name: "تسجيل الدخول" });
      if (status === 401) {
        expect(signIn).toHaveAttribute("href", "/auth/sign-in");
        expect(window.sessionStorage.getItem("skillforge_access_token")).toBeNull();
      } else {
        expect(signIn).toBeNull();
        expect(window.sessionStorage.getItem("skillforge_access_token")).toBe("token");
      }
      expect(router.replace).not.toHaveBeenCalled();
      window.sessionStorage.clear();
    },
  );

  it("sends the user to sign in on 401", async () => {
    get.mockResolvedValue(failed(401));
    render(<SkillDetailPage skillId="demo" />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
  });

  it("renders in English, and the arrow keys follow the left-to-right order (P0-i18n)", async () => {
    render(<SkillDetailPage skillId="demo" />, { locale: "en" });

    await screen.findByRole("heading", { level: 1, name: "Demo skill" });
    expect(screen.getByLabelText("Available platforms")).toHaveTextContent("Claude Code");
    const overview = screen.getByRole("tab", { name: "Overview" });
    overview.focus();
    fireEvent.keyDown(overview, { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: "Versions" })).toHaveAttribute("aria-selected", "true");

    fireEvent.click(screen.getByRole("tab", { name: "Ratings" }));
    expect(screen.getByText("3 ratings")).toBeInTheDocument();
    expect(document.body.textContent?.replace("عربي", "")).not.toMatch(/[\u0600-\u06FF]/);
  });
});

describe("safeHttpUrl", () => {
  it.each([
    ["https://example.com/a", "https://example.com/a"],
    ["http://example.com", "http://example.com/"],
    ["javascript:alert(1)", null],
    [" JAVASCRIPT:alert(1)", null],
    ["data:text/html,<b>x</b>", null],
    ["/relative/path", null],
    ["", null],
    [42, null],
  ])("%s -> %s", (input, expected) => {
    expect(safeHttpUrl(input)).toBe(expected);
  });
});
