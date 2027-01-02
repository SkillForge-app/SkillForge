// P2-1: /admin/skills lists published and taken-down skills, and takes a published one down.
import { fireEvent, render, screen, waitFor, within } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { adminMocks, adminUser, failed, ok, page } from "./admin-fixtures";

const { api, router } = vi.hoisted(() => ({
  api: {} as ReturnType<typeof import("./admin-fixtures").adminMocks>,
  // Stable, as Next's router is: the list effect depends on it.
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/admin/skills",
}));
vi.mock("@/lib/api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/admin")>()),
  adminApi: () => api,
}));

import AdminShell from "@/app/admin/admin-shell";
import AdminSkillsPage from "@/app/admin/skills/page";

const published = {
  id: "s-pub",
  name: "Code reviewer",
  status: "published",
  owner_id: "u1",
  owner_email: "mona@example.com",
  author_deleted: false,
  created_at: "2026-12-01T10:00:00Z",
  taken_down_at: null,
  takedown_reason: null,
};
const takenDown = {
  ...published,
  id: "s-down",
  name: "Scraper",
  status: "taken_down",
  taken_down_at: "2026-12-20T10:00:00Z",
  takedown_reason: "Copied from a paid course",
};
const orphan = {
  ...published,
  id: "s-orphan",
  name: "ملخص الاجتماعات",
  owner_id: null,
  owner_email: null,
  author_deleted: true,
};

function renderPage(locale: "en" | "ar" = "en") {
  return render(
    <AdminShell>
      <AdminSkillsPage />
    </AdminShell>,
    { locale },
  );
}
const card = (name: string) => screen.getByText(name).closest("article") as HTMLElement;

describe("admin skills page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.assign(api, adminMocks());
    window.sessionStorage.clear();
    api.check.mockResolvedValue(ok(adminUser));
    api.skills.mockResolvedValue(page([published, takenDown, orphan]));
  });

  it("lists both states, the author, and a deleted author", async () => {
    renderPage();
    const pub = await waitFor(() => card("Code reviewer"));
    expect(within(pub).getByText("Published")).toBeInTheDocument();
    expect(within(pub).getByText("By mona@example.com")).toBeInTheDocument();
    const down = card("Scraper");
    expect(within(down).getByText("Taken down")).toBeInTheDocument();
    expect(within(down).getByText("Reason: Copied from a paid course")).toBeInTheDocument();
    expect(within(down).queryByRole("button", { name: "Take down" })).toBeNull();
    expect(within(card("ملخص الاجتماعات")).getByText("Author deleted")).toBeInTheDocument();
    expect(api.skills).toHaveBeenLastCalledWith(
      { limit: 20, offset: 0, status: "all" },
      expect.anything(),
    );
  });

  it("shows the empty state and the error state", async () => {
    api.skills.mockResolvedValueOnce(page([]));
    const { unmount } = renderPage();
    expect(await screen.findByText("No skills here.")).toBeInTheDocument();
    unmount();

    api.skills.mockResolvedValueOnce(failed(503));
    renderPage();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We couldn't load this list.");
    expect(alert).toHaveTextContent("The service isn't available right now.");
  });

  it("the filter asks for that status from the first page", async () => {
    api.skills.mockResolvedValueOnce(page([published], 30, 0));
    api.skills.mockResolvedValueOnce(page([published], 30, 20));
    api.skills.mockResolvedValueOnce(page([takenDown], 1, 0));
    renderPage();
    await screen.findByText("1–1 of 30");
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() =>
      expect(api.skills).toHaveBeenLastCalledWith(
        { limit: 20, offset: 20, status: "all" },
        expect.anything(),
      ),
    );
    fireEvent.change(screen.getByRole("combobox", { name: "Show" }), {
      target: { value: "taken_down" },
    });
    await waitFor(() =>
      expect(api.skills).toHaveBeenLastCalledWith(
        { limit: 20, offset: 0, status: "taken_down" },
        expect.anything(),
      ),
    );
    expect(await screen.findByText("Scraper")).toBeInTheDocument();
  });

  it("takes a skill down with a reason, then reloads the list", async () => {
    api.takedown.mockResolvedValue(ok({}));
    api.skills
      .mockResolvedValueOnce(page([published]))
      .mockResolvedValueOnce(page([{ ...takenDown, id: "s-pub", name: "Code reviewer" }]));
    renderPage();
    const pub = await waitFor(() => card("Code reviewer"));
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));
    const reason = within(pub).getByLabelText("Reason for taking down Code reviewer");
    fireEvent.change(reason, { target: { value: "  Breaks the content policy  " } });
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));

    await waitFor(() =>
      expect(api.takedown).toHaveBeenCalledWith("s-pub", "Breaks the content policy"),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Code reviewer was taken down.");
    await waitFor(() =>
      expect(within(card("Code reviewer")).getByText("Taken down")).toBeVisible(),
    );
    expect(api.skills).toHaveBeenCalledTimes(2);
  });

  it("refuses an empty or too long reason without calling the Backend", async () => {
    api.skills.mockResolvedValue(page([published]));
    renderPage();
    const pub = await waitFor(() => card("Code reviewer"));
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));
    fireEvent.change(within(pub).getByRole("textbox"), { target: { value: "   " } });
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));
    expect(within(pub).getByRole("alert")).toHaveTextContent("Write a reason for the takedown.");

    fireEvent.change(within(pub).getByRole("textbox"), { target: { value: "x".repeat(1001) } });
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));
    expect(within(pub).getByRole("alert")).toHaveTextContent(
      "The reason is longer than 1000 characters.",
    );
    expect(api.takedown).not.toHaveBeenCalled();
  });

  it.each([
    [503, "The moderation record isn't available right now, so nothing changed."],
    [404, "This skill no longer exists. Reload the list."],
    [422, "The reason isn't accepted. Check it and try again."],
    [403, "You're no longer an admin. Reload the page."],
    [500, "We couldn't take the skill down. Try again."],
  ])("a %i on takedown shows its message and keeps the skill published", async (status, text) => {
    api.skills.mockResolvedValue(page([published]));
    api.takedown.mockResolvedValue(failed(status));
    renderPage();
    const pub = await waitFor(() => card("Code reviewer"));
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));
    fireEvent.change(within(pub).getByRole("textbox"), { target: { value: "Policy" } });
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));
    expect(await within(pub).findByRole("alert")).toHaveTextContent(text);
    expect(within(pub).getByText("Published")).toBeInTheDocument();
    expect(api.skills).toHaveBeenCalledTimes(1);
  });

  it("cancel closes the form without a call", async () => {
    api.skills.mockResolvedValue(page([published]));
    renderPage();
    const pub = await waitFor(() => card("Code reviewer"));
    fireEvent.click(within(pub).getByRole("button", { name: "Take down" }));
    fireEvent.click(within(pub).getByRole("button", { name: "Cancel" }));
    expect(within(pub).queryByRole("textbox")).toBeNull();
    expect(api.takedown).not.toHaveBeenCalled();
  });

  it("renders in Arabic", async () => {
    renderPage("ar");
    expect(await screen.findByText("صاحبها مسح حسابه")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "اسحب المهارة" })).toHaveLength(2);
  });
});
