// P2-1: /admin/blocked lists safety_block_log rows; read-only, and there is no request text.
import { fireEvent, render, screen, waitFor, within } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { adminMocks, adminUser, failed, ok, page } from "./admin-fixtures";

const { api, router } = vi.hoisted(() => ({
  api: {} as ReturnType<typeof import("./admin-fixtures").adminMocks>,
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/admin/blocked",
}));
vi.mock("@/lib/api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/admin")>()),
  adminApi: () => api,
}));

import AdminShell from "@/app/admin/admin-shell";
import AdminBlockedPage from "@/app/admin/blocked/page";

const attempt = {
  id: "b1",
  created_at: "2026-12-30T09:15:00Z",
  user_id: "u1",
  user_email: "mona@example.com",
  project_id: "1234abcd-0000-4000-8000-000000000000",
  design_run_id: "9876fedc-0000-4000-8000-000000000000",
  stage: "analyze",
  error_code: "request_blocked",
  category: "weapons",
  calls: 1,
  input_tokens: 120,
  output_tokens: 8,
  cost_usd: 0.0012,
};
const gone = {
  ...attempt,
  id: "b2",
  user_email: null,
  design_run_id: null,
  stage: "clarify",
  category: null,
};
const future = { ...attempt, id: "b3", user_email: "omar@example.com", category: "new_category" };
const other = { ...attempt, id: "b4", user_email: "sara@example.com", category: "other" };

function renderPage(locale: "en" | "ar" = "en") {
  return render(
    <AdminShell>
      <AdminBlockedPage />
    </AdminShell>,
    { locale },
  );
}
const card = (text: string) => screen.getByText(text).closest("article") as HTMLElement;

describe("admin blocked attempts page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.assign(api, adminMocks());
    window.sessionStorage.clear();
    api.check.mockResolvedValue(ok(adminUser));
    api.blockedAttempts.mockResolvedValue(page([attempt, gone, future, other]));
  });

  it("shows who, when, the stage, the category and the usage", async () => {
    renderPage();
    expect(
      await screen.findByText(
        "Requests the safety screen refused. The request text is never stored.",
      ),
    ).toBeInTheDocument();
    const row = await waitFor(() => card("mona@example.com"));
    expect(within(row).getByText("Weapons")).toBeInTheDocument();
    expect(within(row).getByText("Blocked at the request")).toBeInTheDocument();
    expect(within(row).getByText("Project 1234abcd")).toHaveAttribute("title", attempt.project_id);
    expect(within(row).getByText("Run 9876fedc")).toBeInTheDocument();
    expect(within(row).getByText("Screen calls: 1")).toBeInTheDocument();
    expect(within(row).getByText("Tokens: 120 in, 8 out")).toBeInTheDocument();
    expect(within(row).getByText("Cost: $0.0012")).toBeInTheDocument();
  });

  it("handles a deleted user, no category, an unknown category and 'other'", async () => {
    renderPage();
    const row = await waitFor(() => card("Deleted user"));
    expect(within(row).getByText("No category")).toBeInTheDocument();
    expect(within(row).getByText("Blocked at the answers")).toBeInTheDocument();
    expect(within(row).queryByText(/^Run /)).toBeNull();
    expect(within(card("omar@example.com")).getByText("new_category")).toBeInTheDocument();
    expect(within(card("sara@example.com")).getByText("Other")).toBeInTheDocument();
  });

  it("is read-only: no buttons on the rows", async () => {
    renderPage();
    const row = await waitFor(() => card("mona@example.com"));
    expect(within(row).queryAllByRole("button")).toEqual([]);
  });

  it("shows the empty state, and an error with retry", async () => {
    api.blockedAttempts.mockResolvedValueOnce(page([]));
    const { unmount } = renderPage();
    expect(await screen.findByText("No blocked attempts.")).toBeInTheDocument();
    unmount();

    api.blockedAttempts.mockResolvedValueOnce(failed(500)).mockResolvedValueOnce(page([attempt]));
    renderPage();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We couldn't load this list.");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("mona@example.com")).toBeInTheDocument();
  });

  it("a network failure says to check the connection", async () => {
    api.blockedAttempts.mockRejectedValue(new TypeError("Failed to fetch"));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Check your internet connection");
  });

  it("renders in Arabic, with Arabic digits", async () => {
    renderPage("ar");
    const row = await waitFor(() => card("mona@example.com"));
    expect(within(row).getByText("أسلحة")).toBeInTheDocument();
    expect(within(row).getByText("التوكنز: ١٢٠ داخل، ٨ خارج")).toBeInTheDocument();
  });
});
