// P2-1: /admin/takedowns lists moderation_audit_log takedowns; read-only.
import { fireEvent, render, screen, waitFor, within } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { adminMocks, adminUser, failed, ok, page } from "./admin-fixtures";

const { api, router } = vi.hoisted(() => ({
  api: {} as ReturnType<typeof import("./admin-fixtures").adminMocks>,
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/admin/takedowns",
}));
vi.mock("@/lib/api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/admin")>()),
  adminApi: () => api,
}));

import AdminShell from "@/app/admin/admin-shell";
import AdminTakedownsPage from "@/app/admin/takedowns/page";

const takedown = {
  id: "t1",
  skill_id: "5ca1ab1e-0000-4000-8000-000000000000",
  skill_name: "Scraper",
  admin_id: "a1",
  admin_email: "admin@example.com",
  reason: "Copied from a paid course",
  created_at: "2026-12-20T10:00:00Z",
};
const orphan = {
  ...takedown,
  id: "t2",
  skill_name: null,
  admin_email: null,
  reason: "سياسة المحتوى",
};

function renderPage(locale: "en" | "ar" = "en") {
  return render(
    <AdminShell>
      <AdminTakedownsPage />
    </AdminShell>,
    { locale },
  );
}
const card = (text: string) => screen.getByText(text).closest("article") as HTMLElement;

describe("admin takedowns page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.assign(api, adminMocks());
    window.sessionStorage.clear();
    api.check.mockResolvedValue(ok(adminUser));
    api.takedowns.mockResolvedValue(page([takedown, orphan]));
  });

  it("shows the skill, the reason, the admin and the skill id", async () => {
    renderPage();
    const row = await waitFor(() => card("Scraper"));
    expect(within(row).getByText("Copied from a paid course")).toBeInTheDocument();
    expect(within(row).getByText("By admin@example.com")).toBeInTheDocument();
    expect(within(row).getByText("Skill 5ca1ab1e")).toHaveAttribute("title", takedown.skill_id);
    expect(api.takedowns).toHaveBeenLastCalledWith({ limit: 20, offset: 0 }, expect.anything());
  });

  it("a deleted skill or admin has its own label, and the reason keeps its direction", async () => {
    renderPage();
    const row = await waitFor(() => card("Deleted skill"));
    expect(within(row).getByText("Deleted admin")).toBeInTheDocument();
    expect(within(row).getByText("سياسة المحتوى")).toHaveAttribute("dir", "auto");
  });

  it("is read-only: no buttons on the rows", async () => {
    renderPage();
    const row = await waitFor(() => card("Scraper"));
    expect(within(row).queryAllByRole("button")).toEqual([]);
  });

  it("shows the empty state, and an error with retry", async () => {
    api.takedowns.mockResolvedValueOnce(page([]));
    const { unmount } = renderPage();
    expect(await screen.findByText("No takedowns yet.")).toBeInTheDocument();
    unmount();

    api.takedowns.mockResolvedValueOnce(failed(502)).mockResolvedValueOnce(page([takedown]));
    renderPage();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We couldn't load this list.");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Scraper")).toBeInTheDocument();
  });

  it("pages forward and back", async () => {
    api.takedowns
      .mockResolvedValueOnce(page([takedown], 21, 0))
      .mockResolvedValueOnce(page([orphan], 21, 20))
      .mockResolvedValueOnce(page([takedown], 21, 0));
    renderPage();
    expect(await screen.findByText("1–1 of 21")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("21–21 of 21")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(await screen.findByText("1–1 of 21")).toBeInTheDocument();
    expect(api.takedowns).toHaveBeenLastCalledWith({ limit: 20, offset: 0 }, expect.anything());
  });

  it("renders in Arabic", async () => {
    renderPage("ar");
    expect(await screen.findByText("مهارة اتمسحت")).toBeInTheDocument();
    expect(screen.getByText("سحبها admin@example.com")).toBeInTheDocument();
  });
});
