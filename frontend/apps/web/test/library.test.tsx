import { act, fireEvent, render, screen, waitFor } from "./render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { listPublic, searchPublic } = vi.hoisted(() => ({
  listPublic: vi.fn(),
  searchPublic: vi.fn(),
}));

vi.mock("@/lib/api/registry", () => ({ registryApi: () => ({ listPublic, searchPublic }) }));
// The header language toggle refreshes the router after a switch.
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import LibraryPage from "@/app/library/library-page";

function ok<T>(data: T) {
  return { data, error: undefined, response: { ok: true, status: 200 } };
}
function failed(status: number) {
  return { data: undefined, error: { detail: "English detail" }, response: { ok: false, status } };
}
function skill(id: string, name: string, createdAt = "2026-01-01T00:00:00Z") {
  return { id, user_id: "user-1", name, description: null, is_public: true, created_at: createdAt };
}

describe("public skill library", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listPublic.mockResolvedValue(ok([skill("s1", "Code reviewer")]));
    searchPublic.mockResolvedValue(ok([]));
  });
  afterEach(() => vi.useRealTimers());

  it("shows a loading state until the registry answers", () => {
    listPublic.mockReturnValue(new Promise(() => {}));
    render(<LibraryPage />);

    expect(screen.getByRole("status")).toHaveTextContent("جارٍ تحميل المهارات");
    expect(screen.getByRole("region", { name: "اكتشف المهارات المنشورة" })).toHaveAttribute(
      "aria-busy",
      "true",
    );
  });

  it("lists the public skills, with the English name in its own direction", async () => {
    render(<LibraryPage />);

    const name = await screen.findByRole("heading", { level: 3, name: "Code reviewer" });
    expect(name).toHaveAttribute("dir", "auto");
    expect(screen.getByText("لا يوجد وصف لهذه المهارة.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "التفاصيل" })).toHaveAttribute("href", "/library/s1");
    expect(screen.getByText("مهارة واحدة")).toBeInTheDocument();
    expect(listPublic).toHaveBeenCalledWith({ limit: 100, offset: 0 }, expect.any(AbortSignal));
  });

  it("shows the empty state when the registry has no skills", async () => {
    listPublic.mockResolvedValue(ok([]));
    render(<LibraryPage />);

    expect(
      await screen.findByRole("heading", { name: "لسه مفيش مهارات منشورة" }),
    ).toBeInTheDocument();
  });

  it("searches after the user stops typing, and says when nothing matches", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<LibraryPage />);
    await screen.findByRole("heading", { level: 3, name: "Code reviewer" });

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "  pdf  " } });
    expect(searchPublic).not.toHaveBeenCalled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(searchPublic).toHaveBeenCalledWith(
      { q: "pdf", limit: 100, offset: 0 },
      expect.any(AbortSignal),
    );
    expect(await screen.findByRole("heading", { name: "مفيش نتائج للبحث ده" })).toBeInTheDocument();
  });

  it.each([
    [500, "حاول تاني."],
    [503, "الخدمة مش متاحة دلوقتي"],
  ])("shows Arabic text, not the Backend detail, on %i", async (status, expected) => {
    listPublic.mockResolvedValue(failed(status));
    render(<LibraryPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نحمّل مكتبة المهارات.");
    expect(alert).toHaveTextContent(expected);
    expect(alert).not.toHaveTextContent("English detail");
  });

  it("shows the network text, not 'Failed to fetch', when fetch rejects", async () => {
    listPublic.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<LibraryPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة");
    expect(alert).not.toHaveTextContent("Failed to fetch");
    await waitFor(() => expect(screen.queryByText(/^(\d+ مهارات|مهارة واحدة)$/)).toBeNull());
  });

  it("renders in English when the locale is English (P0-i18n)", async () => {
    render(<LibraryPage />, { locale: "en" });

    expect(await screen.findByRole("heading", { level: 3, name: "Code reviewer" })).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: "Discover published skills" })).toBeVisible();
    expect(screen.getByText("1 skill")).toBeInTheDocument();
    expect(screen.getByText("This skill has no description.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Details" })).toHaveAttribute("href", "/library/s1");
    // Only the toggle's own label is Arabic.
    expect(document.body.textContent?.replace("عربي", "")).not.toMatch(/[\u0600-\u06FF]/);
  });

  it("shows the English error text, not the Backend detail, in English", async () => {
    listPublic.mockResolvedValue(failed(503));
    render(<LibraryPage />, { locale: "en" });

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).not.toMatch(/[\u0600-\u06FF]/);
    expect(alert).not.toHaveTextContent("English detail");
  });
});
