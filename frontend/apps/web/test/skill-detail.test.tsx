import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { get, listVersions, ratingSummary, router } = vi.hoisted(() => ({
  get: vi.fn(),
  listVersions: vi.fn(),
  ratingSummary: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/registry", () => ({
  registryApi: () => ({ get, listVersions, ratingSummary }),
}));

import SkillDetailPage from "@/app/library/[skillId]/skill-detail-page";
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
function version(sources: unknown[] = []) {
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
      targets: ["claude_code", "codex"],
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

  it("sends the user to sign in on 401", async () => {
    get.mockResolvedValue(failed(401));
    render(<SkillDetailPage skillId="demo" />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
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
