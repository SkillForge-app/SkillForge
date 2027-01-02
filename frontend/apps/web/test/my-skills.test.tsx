import { fireEvent, render, screen, waitFor, within } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { listMine, listProjects, listForProject, router } = vi.hoisted(() => ({
  listMine: vi.fn(),
  listProjects: vi.fn(),
  listForProject: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/registry", () => ({ registryApi: () => ({ listMine }) }));
vi.mock("@/lib/api/projects", () => ({ projectsApi: () => ({ list: listProjects }) }));
vi.mock("@/lib/api/design-runs", () => ({ designRunsApi: () => ({ listForProject }) }));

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

const project = (id: string, day: number, name = `Project ${id}`) => ({
  id,
  name,
  description: null,
  created_at: `2026-12-${String(day).padStart(2, "0")}T00:00:00Z`,
  updated_at: `2026-12-${String(day).padStart(2, "0")}T00:00:00Z`,
});
const run = (id: string, status: string, day = 1) => ({
  id,
  status,
  questions: [],
  created_at: `2026-12-${String(day).padStart(2, "0")}T00:00:00Z`,
  updated_at: `2026-12-${String(day).padStart(2, "0")}T00:00:00Z`,
});
/** One project per status, and the design runs of each. */
function showWork(statuses: string[]) {
  listProjects.mockResolvedValue(ok(statuses.map((status, i) => project(status, i + 1))));
  listForProject.mockImplementation(async (id: string) =>
    ok([run(`run-${id}`, id, statuses.indexOf(id) + 1)]),
  );
}
const workSection = () => screen.getByRole("region", { name: "طلباتك" });
const librarySection = () => screen.getByRole("region", { name: "مهاراتك في المكتبة" });

describe("My Skills page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    listMine.mockResolvedValue(ok(skills));
    listProjects.mockResolvedValue(ok([]));
    listForProject.mockResolvedValue(ok([]));
  });

  it("shows a loading state for both lists until they answer", () => {
    listMine.mockReturnValue(new Promise(() => {}));
    listProjects.mockReturnValue(new Promise(() => {}));
    render(<MySkillsPage />);

    expect(within(workSection()).getByRole("status")).toHaveTextContent("جارٍ تحميل طلباتك");
    expect(within(librarySection()).getByRole("status")).toHaveTextContent("جارٍ تحميل مهاراتك");
    expect(screen.getByRole("region", { name: "مهاراتي" })).toHaveAttribute("aria-busy", "true");
  });

  it("lists the user's skills, newest first, with API text in its own direction", async () => {
    render(<MySkillsPage />);

    await screen.findByRole("heading", { level: 3, name: "Code reviewer" });
    const names = within(librarySection()).getAllByRole("heading", { level: 3 });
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

  it("shows one empty state with a link to create the first skill", async () => {
    listMine.mockResolvedValue(ok([]));
    render(<MySkillsPage />);

    expect(
      await screen.findByRole("heading", { name: "لسه ما أنشأتش مهارات" }),
    ).toBeInTheDocument();
    const emptyState = screen.getByRole("status");
    expect(screen.queryByRole("region", { name: "طلباتك" })).toBeNull();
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

  it("lists the latest design run of each project, with its status and next step", async () => {
    listMine.mockResolvedValue(ok([]));
    showWork(["completed", "needs_input", "blocked", "running", "awaiting_decision", "brand_new"]);
    render(<MySkillsPage />);

    await screen.findByRole("heading", { level: 3, name: "Project completed" });
    const cards = within(workSection()).getAllByRole("article");
    const seen = cards.map((card) => [
      within(card).getByRole("heading").textContent,
      card.querySelector(".my-skills-status")?.textContent,
      within(card).queryByRole("link")?.textContent ?? null,
      within(card).queryByRole("link")?.getAttribute("href") ?? null,
    ]);
    expect(seen).toEqual([
      ["Project brand_new", "حالة غير معروفة", null, null],
      ["Project awaiting_decision", "مستنية قرارك", null, null],
      ["Project running", "قيد التنفيذ", "تابع التقدّم", "/skills/jobs/run-running"],
      ["Project blocked", "اتوقفت", "شوف التفاصيل", "/skills/jobs/run-blocked"],
      [
        "Project needs_input",
        "مستنية إجاباتك",
        "جاوب على الأسئلة",
        "/skills/requests/run-needs_input/questions",
      ],
      ["Project completed", "جاهزة", "اعرض النتيجة", "/skills/jobs/run-completed/result"],
    ]);
    expect(within(cards[0]!).getByRole("heading")).toHaveAttribute("dir", "auto");
    // An empty Registry is not shown as a second, empty list.
    expect(screen.queryByRole("region", { name: "مهاراتك في المكتبة" })).toBeNull();
  });

  it("uses the newest run and hides a project that has none", async () => {
    listProjects.mockResolvedValue(ok([project("a", 2), project("b", 1)]));
    listForProject.mockImplementation(async (id: string) =>
      ok(id === "a" ? [run("newest", "completed", 5), run("older", "failed", 3)] : []),
    );
    render(<MySkillsPage />);

    await screen.findByRole("heading", { level: 3, name: "Project a" });
    expect(within(workSection()).getAllByRole("article")).toHaveLength(1);
    expect(screen.getByRole("link", { name: "اعرض النتيجة" })).toHaveAttribute(
      "href",
      "/skills/jobs/newest/result",
    );
  });

  it("looks at the 20 newest projects only, and says so", async () => {
    listProjects.mockResolvedValue(
      ok(Array.from({ length: 23 }, (_, i) => project(`p${i + 1}`, i + 1))),
    );
    listForProject.mockImplementation(async (id: string) => ok([run(`run-${id}`, "completed")]));
    render(<MySkillsPage />);

    await screen.findByRole("heading", { level: 3, name: "Project p23" });
    expect(listForProject).toHaveBeenCalledTimes(20);
    expect(listForProject).not.toHaveBeenCalledWith("p3", expect.anything());
    expect(listForProject).toHaveBeenCalledWith("p4", { signal: expect.any(AbortSignal) });
    expect(screen.getByText("بنعرض طلبات أحدث 20 مشروع بس.")).toBeInTheDocument();
  });

  it("offers to create a skill when there are library skills but no requests", async () => {
    render(<MySkillsPage />);

    await screen.findByRole("heading", { name: "مفيش طلبات لسه." });
    expect(within(workSection()).getByRole("link", { name: "أنشئ مهارة" })).toHaveAttribute(
      "href",
      "/skills/new",
    );
  });

  it("keeps the library list when the requests fail, then loads them on retry", async () => {
    showWork(["completed"]);
    listProjects.mockResolvedValueOnce(failed(500));
    render(<MySkillsPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("ماقدرناش نحمّل طلباتك. حاول تاني.");
    expect(alert).not.toHaveTextContent("English detail");
    expect(screen.getByRole("heading", { level: 3, name: "Code reviewer" })).toBeInTheDocument();

    fireEvent.click(within(alert).getByRole("button", { name: "حاول تاني" }));
    expect(
      await screen.findByRole("heading", { level: 3, name: "Project completed" }),
    ).toBeInTheDocument();
    expect(listProjects).toHaveBeenCalledTimes(2);
    expect(listMine).toHaveBeenCalledTimes(1);
  });

  it("shows an error when no project's runs can be loaded", async () => {
    listProjects.mockResolvedValue(ok([project("a", 1)]));
    listForProject.mockResolvedValue(failed(503));
    render(<MySkillsPage />);

    expect(await screen.findByRole("alert")).toHaveTextContent("الخدمة مش متاحة دلوقتي");
  });

  it("shows what it can when one project fails, and skips a deleted one", async () => {
    listProjects.mockResolvedValue(
      ok([project("fine", 3), project("broken", 2), project("deleted", 1)]),
    );
    listForProject.mockImplementation(async (id: string) => {
      if (id === "broken") throw new TypeError("Failed to fetch");
      return id === "deleted" ? failed(404) : ok([run("r1", "completed")]);
    });
    render(<MySkillsPage />);

    await screen.findByRole("heading", { level: 3, name: "Project fine" });
    expect(screen.getByRole("alert")).toHaveTextContent("ماقدرناش نحمّل حالة بعض الطلبات.");
    expect(within(workSection()).getAllByRole("article")).toHaveLength(1);
  });

  it.each([
    ["the project list", () => listProjects.mockResolvedValue(failed(401))],
    [
      "one project's runs",
      () => {
        listProjects.mockResolvedValue(ok([project("a", 1)]));
        listForProject.mockResolvedValue(failed(401));
      },
    ],
  ])("sends the user to sign in on a 401 from %s", async (_, arrange) => {
    window.sessionStorage.setItem("skillforge_access_token", "token");
    arrange();
    render(<MySkillsPage />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
    expect(window.sessionStorage.getItem("skillforge_access_token")).toBeNull();
  });

  it("shows the network text, not 'Failed to fetch', when fetch rejects", async () => {
    listMine.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<MySkillsPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("مش قادرين نوصل للخدمة");
    expect(alert).not.toHaveTextContent("Failed to fetch");
  });

  it("renders in English when the locale is English (P0-i18n)", async () => {
    showWork(["needs_input"]);
    render(<MySkillsPage />, { locale: "en" });

    await screen.findByRole("heading", { level: 3, name: "Code reviewer" });
    expect(screen.getByRole("heading", { level: 1, name: "My skills" })).toBeVisible();
    const work = screen.getByRole("region", { name: "Your requests" });
    expect(await within(work).findByText("Waiting for your answers")).toBeInTheDocument();
    expect(within(work).getByRole("link", { name: /Answer the questions/ })).toBeInTheDocument();
    const library = screen.getByRole("region", { name: "Your skills in the library" });
    expect(within(library).getAllByRole("link", { name: "View details" })[0]).toHaveAttribute(
      "href",
      "/library/s1",
    );
    // The toggle's label and the user's own Arabic skill name are the only Arabic on the page.
    const text = document.body.textContent?.replace("عربي", "").replace("ملخص الاجتماعات", "");
    expect(text).not.toMatch(/[\u0600-\u06FF]/);
  });
});
