import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { listMine, router } = vi.hoisted(() => ({
  listMine: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/registry", () => ({ registryApi: () => ({ listMine }) }));

import MySkillsPage from "@/app/my/skills/page";

function ok<T>(data: T) {
  return { data, error: undefined, response: { ok: true, status: 200 } };
}
function failed(status: number) {
  return { data: undefined, error: { detail: "English detail" }, response: { ok: false, status } };
}
const skills = [
  {
    id: "s1",
    user_id: "user-1",
    name: "Code reviewer",
    description: "Reviews pull requests.",
    is_public: true,
    created_at: "2026-01-02T00:00:00Z",
  },
  {
    id: "s2",
    user_id: "user-1",
    name: "ملخص الاجتماعات",
    description: null,
    is_public: false,
    created_at: "2026-01-01T00:00:00Z",
  },
];

describe("My Skills page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    listMine.mockResolvedValue(ok(skills));
  });

  it("shows a loading state until the registry answers", () => {
    listMine.mockReturnValue(new Promise(() => {}));
    render(<MySkillsPage />);

    expect(screen.getByRole("status")).toHaveTextContent("جارٍ تحميل مهاراتك");
    expect(screen.getByRole("region", { name: "مهاراتي" })).toHaveAttribute("aria-busy", "true");
  });

  it("lists the user's skills, newest first, with API text in its own direction", async () => {
    render(<MySkillsPage />);

    await screen.findByRole("heading", { level: 3, name: "Code reviewer" });
    const names = screen.getAllByRole("heading", { level: 3 });
    expect(names.map((name) => name.textContent)).toEqual(["Code reviewer", "ملخص الاجتماعات"]);
    expect(names[0]).toHaveAttribute("dir", "auto");
    expect(screen.getByText("Reviews pull requests.")).toHaveAttribute("dir", "auto");
    expect(screen.getAllByRole("link", { name: "عرض التفاصيل" })[0]).toHaveAttribute(
      "href",
      "/library/s1",
    );
    expect(listMine).toHaveBeenCalledWith({ limit: 100, offset: 0 }, expect.any(AbortSignal));
  });

  it("filters by visibility and says when nothing matches", async () => {
    render(<MySkillsPage />);
    await screen.findByRole("heading", { level: 3, name: "Code reviewer" });

    fireEvent.change(screen.getByRole("combobox", { name: "الظهور" }), {
      target: { value: "private" },
    });
    expect(screen.queryByRole("heading", { level: 3, name: "Code reviewer" })).toBeNull();
    expect(screen.getByRole("heading", { level: 3, name: "ملخص الاجتماعات" })).toBeInTheDocument();

    fireEvent.change(screen.getByRole("textbox", { name: "ابحث في مهاراتي" }), {
      target: { value: "nothing like this" },
    });
    expect(screen.getByRole("heading", { name: "مفيش مهارات مطابقة" })).toBeInTheDocument();
  });

  it("shows the empty state with a link to create the first skill", async () => {
    listMine.mockResolvedValue(ok([]));
    render(<MySkillsPage />);

    expect(
      await screen.findByRole("heading", { name: "لسه ما أنشأتش مهارات" }),
    ).toBeInTheDocument();
    const emptyState = screen.getByRole("status");
    expect(within(emptyState).getByRole("link", { name: "أنشئ مهارة" })).toHaveAttribute(
      "href",
      "/skills/new",
    );
  });

  it("clears the session and sends the user to sign in on 401", async () => {
    window.sessionStorage.setItem("skillforge_access_token", "token");
    listMine.mockResolvedValue(failed(401));
    render(<MySkillsPage />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
    expect(window.sessionStorage.getItem("skillforge_access_token")).toBeNull();
  });

  it.each([
    [500, "حاول تاني."],
    [503, "الخدمة مش متاحة دلوقتي"],
  ])("shows Arabic text and a retry on %i, then loads on retry", async (status, expected) => {
    listMine.mockResolvedValueOnce(failed(status));
    render(<MySkillsPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نحمّل مهاراتك.");
    expect(alert).toHaveTextContent(expected);
    expect(alert).not.toHaveTextContent("English detail");

    fireEvent.click(screen.getByRole("button", { name: "حاول تاني" }));
    expect(
      await screen.findByRole("heading", { level: 3, name: "Code reviewer" }),
    ).toBeInTheDocument();
    expect(listMine).toHaveBeenCalledTimes(2);
  });

  it("shows the network text, not 'Failed to fetch', when fetch rejects", async () => {
    listMine.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<MySkillsPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة");
    expect(alert).not.toHaveTextContent("Failed to fetch");
  });
});
