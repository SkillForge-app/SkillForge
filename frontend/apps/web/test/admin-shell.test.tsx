// P2-1: /admin sits behind /auth/admin/check; the home sidebar links to it only for admins.
import { fireEvent, render, screen, waitFor } from "./render";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { adminMocks, adminUser, failed, ok, page } from "./admin-fixtures";

const { api, router, me, nav } = vi.hoisted(() => ({
  api: {} as ReturnType<typeof import("./admin-fixtures").adminMocks>,
  router: { replace: vi.fn(), push: vi.fn(), refresh: vi.fn() },
  me: vi.fn(),
  nav: { pathname: "/admin/users", redirect: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => nav.pathname,
  redirect: nav.redirect,
}));
vi.mock("@/lib/api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/admin")>()),
  adminApi: () => api,
}));
vi.mock("@/lib/api/auth", () => ({ authApi: () => ({ me }) }));

import AdminShell from "@/app/admin/admin-shell";
import AdminIndex from "@/app/admin/page";
import AdminUsersPage from "@/app/admin/users/page";
import Home from "@/app/page";

function renderAdmin(locale: "en" | "ar" = "en") {
  return render(
    <AdminShell>
      <AdminUsersPage />
    </AdminShell>,
    { locale },
  );
}

describe("admin shell", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.assign(api, adminMocks());
    window.sessionStorage.clear();
    window.sessionStorage.setItem("skillforge_access_token", "token");
    nav.pathname = "/admin/users";
    api.check.mockResolvedValue(ok(adminUser));
    api.users.mockResolvedValue(page([]));
  });

  it("/admin opens the users section", () => {
    AdminIndex();
    expect(nav.redirect).toHaveBeenCalledWith("/admin/users");
  });

  it("checks access before it loads anything", async () => {
    api.check.mockReturnValue(new Promise(() => {}));
    renderAdmin();
    expect(screen.getByRole("status")).toHaveTextContent("Checking your access…");
    expect(api.users).not.toHaveBeenCalled();
    expect(screen.queryByRole("navigation", { name: "Admin sections" })).toBeNull();
  });

  it("shows 'Admins only' on a 403 and loads no list", async () => {
    api.check.mockResolvedValue(failed(403, "Admin access required"));
    renderAdmin();
    expect(await screen.findByRole("alert")).toHaveTextContent("Admins only");
    expect(screen.getByRole("link", { name: "Back to home" })).toHaveAttribute("href", "/");
    expect(api.users).not.toHaveBeenCalled();
    expect(screen.queryByText("English detail")).toBeNull();
  });

  it("shows the 403 state in Arabic", async () => {
    api.check.mockResolvedValue(failed(403));
    renderAdmin("ar");
    expect(await screen.findByRole("alert")).toHaveTextContent("للمشرفين بس");
  });

  it("sends a signed-out visitor to sign-in and forgets the token", async () => {
    api.check.mockResolvedValue(failed(401));
    renderAdmin();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
    expect(window.sessionStorage.getItem("skillforge_access_token")).toBeNull();
    expect(api.users).not.toHaveBeenCalled();
  });

  it("a failed check can be retried", async () => {
    api.check.mockResolvedValueOnce(failed(503)).mockResolvedValueOnce(ok(adminUser));
    renderAdmin();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We couldn't check your access.");
    expect(alert).toHaveTextContent("The service isn't available right now.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("navigation", { name: "Admin sections" })).toBeInTheDocument();
    expect(api.check).toHaveBeenCalledTimes(2);
  });

  it("an admin sees the four sections, with the current one marked", async () => {
    nav.pathname = "/admin/users";
    renderAdmin();
    const tabs = await screen.findByRole("navigation", { name: "Admin sections" });
    const links = Array.from(tabs.querySelectorAll("a"));
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["Users", "/admin/users"],
      ["Skills", "/admin/skills"],
      ["Blocked attempts", "/admin/blocked"],
      ["Takedowns", "/admin/takedowns"],
    ]);
    expect(screen.getByRole("link", { name: "Users" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Skills" })).not.toHaveAttribute("aria-current");
  });

  it("has no axe violations, in English and in Arabic", async () => {
    api.users.mockResolvedValue(
      page([
        {
          id: "u1",
          email: "mona@example.com",
          role: "user",
          is_active: true,
          created_at: "2026-12-01T00:00:00Z",
          project_count: 2,
        },
      ]),
    );
    for (const locale of ["en", "ar"] as const) {
      const { container, unmount } = renderAdmin(locale);
      await screen.findByText("mona@example.com");
      expect((await axe(container)).violations).toEqual([]);
      unmount();
    }
  });
});

describe("home sidebar Admin link", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
  });

  it("shows the link to an admin", async () => {
    window.sessionStorage.setItem("skillforge_access_token", "token");
    me.mockResolvedValue(ok(adminUser));
    render(<Home />, { locale: "en" });
    expect(await screen.findByRole("link", { name: "Admin" })).toHaveAttribute("href", "/admin");
  });

  it("hides the link from a normal user", async () => {
    window.sessionStorage.setItem("skillforge_access_token", "token");
    me.mockResolvedValue(ok({ ...adminUser, role: "user", full_name: "Mona" }));
    render(<Home />, { locale: "en" });
    await screen.findByText("Mona");
    expect(screen.queryByRole("link", { name: "Admin" })).toBeNull();
  });

  it("hides the link when signed out", () => {
    render(<Home />, { locale: "en" });
    expect(me).not.toHaveBeenCalled();
    expect(screen.queryByRole("link", { name: "Admin" })).toBeNull();
  });

  it("hides the link again after sign-out", async () => {
    window.sessionStorage.setItem("skillforge_access_token", "token");
    me.mockResolvedValue(ok(adminUser));
    render(<Home />, { locale: "en" });
    await screen.findByRole("link", { name: "Admin" });
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(screen.queryByRole("link", { name: "Admin" })).toBeNull();
  });
});
