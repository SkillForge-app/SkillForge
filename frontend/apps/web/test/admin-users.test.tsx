// P2-1: /admin/users lists accounts and switches a role; nothing else on it writes.
import { fireEvent, render, screen, waitFor, within } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { adminId, adminMocks, adminUser, failed, ok, page } from "./admin-fixtures";

const { api, router } = vi.hoisted(() => ({
  api: {} as ReturnType<typeof import("./admin-fixtures").adminMocks>,
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/admin/users" }));
vi.mock("@/lib/api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/admin")>()),
  adminApi: () => api,
}));

import AdminShell from "@/app/admin/admin-shell";
import AdminUsersPage from "@/app/admin/users/page";

const self = {
  id: adminId,
  email: "admin@example.com",
  role: "admin",
  is_active: true,
  created_at: "2026-11-01T10:00:00Z",
  project_count: 0,
};
const mona = {
  id: "u-mona",
  email: "mona@example.com",
  role: "user",
  is_active: true,
  created_at: "2026-12-01T10:00:00Z",
  project_count: 3,
};
const omar = {
  id: "u-omar",
  email: "omar@example.com",
  role: "admin",
  is_active: false,
  created_at: "2026-12-02T10:00:00Z",
  project_count: 1,
};

function renderPage(locale: "en" | "ar" = "en") {
  return render(
    <AdminShell>
      <AdminUsersPage />
    </AdminShell>,
    { locale },
  );
}
const card = (email: string) => screen.getByText(email).closest("article") as HTMLElement;

describe("admin users page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.assign(api, adminMocks());
    window.sessionStorage.clear();
    api.check.mockResolvedValue(ok(adminUser));
    api.users.mockResolvedValue(page([omar, mona, self]));
  });

  it("shows loading, then each user's role, state and project count", async () => {
    api.users.mockReturnValueOnce(new Promise(() => {}));
    const { unmount } = renderPage();
    expect(await screen.findByText("Loading…")).toBeInTheDocument();
    unmount();

    renderPage();
    const monaCard = await waitFor(() => card("mona@example.com"));
    expect(within(monaCard).getByText("User")).toBeInTheDocument();
    expect(within(monaCard).getByText("3 projects")).toBeInTheDocument();
    const omarCard = card("omar@example.com");
    expect(within(omarCard).getByText("Admin")).toBeInTheDocument();
    expect(within(omarCard).getByText("Inactive")).toBeInTheDocument();
    expect(within(omarCard).getByText("1 project")).toBeInTheDocument();
    expect(api.users).toHaveBeenLastCalledWith({ limit: 20, offset: 0 }, expect.anything());
  });

  it("shows the empty state", async () => {
    api.users.mockResolvedValue(page([]));
    renderPage();
    expect(await screen.findByText("No users yet.")).toBeInTheDocument();
  });

  it("shows an error with retry, never the Backend's detail", async () => {
    api.users.mockResolvedValueOnce(failed(500)).mockResolvedValueOnce(page([mona]));
    renderPage();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We couldn't load this list.");
    expect(screen.queryByText(/English detail/)).toBeNull();
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("mona@example.com")).toBeInTheDocument();
  });

  it("a 401 on the list goes to sign-in", async () => {
    api.users.mockResolvedValue(failed(401));
    renderPage();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
  });

  it("pages through the list", async () => {
    api.users.mockResolvedValueOnce(page([mona], 45, 0));
    api.users.mockResolvedValueOnce(page([omar], 45, 20));
    renderPage();
    expect(await screen.findByText("1–1 of 45")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("omar@example.com")).toBeInTheDocument();
    expect(api.users).toHaveBeenLastCalledWith({ limit: 20, offset: 20 }, expect.anything());
    expect(screen.getByRole("button", { name: "Previous page" })).toBeEnabled();
  });

  it("your own row cannot change its role", async () => {
    renderPage();
    const mine = await waitFor(() => card("admin@example.com"));
    expect(within(mine).getByText("This is you")).toBeInTheDocument();
    expect(within(mine).getByRole("button", { name: "Make normal user" })).toBeDisabled();
  });

  it("makes a user an admin after a confirm step", async () => {
    api.setRole.mockResolvedValue(ok({ ...mona, role: "admin" }));
    renderPage();
    const monaCard = await waitFor(() => card("mona@example.com"));
    fireEvent.click(within(monaCard).getByRole("button", { name: "Make admin" }));
    expect(within(monaCard).getByText("Make mona@example.com an admin?")).toBeInTheDocument();
    expect(api.setRole).not.toHaveBeenCalled();

    fireEvent.click(within(monaCard).getByRole("button", { name: "Confirm" }));
    expect(await within(monaCard).findByRole("status")).toHaveTextContent(
      "mona@example.com is now an admin.",
    );
    expect(api.setRole).toHaveBeenCalledWith("u-mona", "admin");
    expect(within(monaCard).getByText("Admin")).toBeInTheDocument();
    expect(within(monaCard).getByRole("button", { name: "Make normal user" })).toBeEnabled();
  });

  it("cancel sends nothing", async () => {
    renderPage();
    const monaCard = await waitFor(() => card("mona@example.com"));
    fireEvent.click(within(monaCard).getByRole("button", { name: "Make admin" }));
    fireEvent.click(within(monaCard).getByRole("button", { name: "Cancel" }));
    expect(api.setRole).not.toHaveBeenCalled();
    expect(within(monaCard).getByRole("button", { name: "Make admin" })).toBeInTheDocument();
  });

  it.each([
    [
      409,
      "At least one active administrator is required",
      "last_admin_required",
      "We couldn't change the role. At least one active admin has to remain.",
    ],
    [
      409,
      "You cannot change your own role",
      "cannot_change_own_role",
      "We couldn't change the role. You can't change your own role.",
    ],
    // P1-8: the code decides, never the English detail; a 409 without a code is a plain failure.
    [409, "You cannot change your own role", undefined, "We couldn't change the role. Try again."],
    [403, "Admin access required", undefined, "You're no longer an admin. Reload the page."],
    [404, "User not found", undefined, "This user no longer exists. Reload the list."],
    [500, "boom", undefined, "We couldn't change the role. Try again."],
  ])(
    "a %i (%s, code %s) shows its own message and leaves the role",
    async (status, detail, code, text) => {
      api.setRole.mockResolvedValue(failed(status, detail, code));
      renderPage();
      const omarCard = await waitFor(() => card("omar@example.com"));
      fireEvent.click(within(omarCard).getByRole("button", { name: "Make normal user" }));
      fireEvent.click(within(omarCard).getByRole("button", { name: "Confirm" }));
      expect(await within(omarCard).findByRole("alert")).toHaveTextContent(text);
      expect(within(omarCard).getByText("Admin")).toBeInTheDocument();
      expect(screen.queryByText(detail)).toBeNull();
    },
  );

  it("a network failure on the switch shows the generic message", async () => {
    api.setRole.mockRejectedValue(new TypeError("Failed to fetch"));
    renderPage();
    const monaCard = await waitFor(() => card("mona@example.com"));
    fireEvent.click(within(monaCard).getByRole("button", { name: "Make admin" }));
    fireEvent.click(within(monaCard).getByRole("button", { name: "Confirm" }));
    expect(await within(monaCard).findByRole("alert")).toHaveTextContent(
      "We couldn't change the role. Try again.",
    );
  });

  it("shows a role-switch code in Arabic", async () => {
    api.setRole.mockResolvedValue(
      failed(409, "At least one active administrator is required", "last_admin_required"),
    );
    renderPage("ar");
    const omarCard = await waitFor(() => card("omar@example.com"));
    fireEvent.click(within(omarCard).getAllByRole("button")[0]);
    fireEvent.click(within(omarCard).getAllByRole("button")[0]);
    expect(await within(omarCard).findByRole("alert")).toHaveTextContent(
      "ماقدرناش نغيّر الدور. لازم يفضل مشرف واحد نشط على الأقل.",
    );
  });

  it("renders in Arabic with the Arabic plural", async () => {
    renderPage("ar");
    const monaCard = await waitFor(() => card("mona@example.com"));
    expect(within(monaCard).getByText("3 مشاريع")).toBeInTheDocument();
    expect(within(monaCard).getByRole("button", { name: "خليه مشرف" })).toBeInTheDocument();
  });
});
