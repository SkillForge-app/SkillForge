import { fireEvent, render, screen, waitFor } from "./render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { me, deleteMe, router } = vi.hoisted(() => ({
  me: vi.fn(),
  deleteMe: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/api/registry", () => ({ registryApi: () => ({ listMine: vi.fn(async () => ok([])) }) }));
vi.mock("@/lib/api/projects", () => ({ projectsApi: () => ({ list: vi.fn(async () => ok([])) }) }));
vi.mock("@/lib/api/auth", () => ({ authApi: () => ({ me, deleteMe }) }));

import AccountPage from "@/app/account/page";
import Home from "@/app/page";
import MySkillsPage from "@/app/my/skills/page";

const tokenKey = "skillforge_access_token";
const user = {
  id: "9fb8fe13-f21b-423f-a5f0-83cb884a17a0",
  email: "mona@example.com",
  full_name: "Mona Adel",
  role: "user",
  is_active: true,
  created_at: "2026-12-27T10:00:00Z",
};

function ok<T>(data: T) {
  return { data, error: undefined, response: new Response(JSON.stringify(data), { status: 200 }) };
}
function deleted() {
  return { data: undefined, error: undefined, response: new Response(null, { status: 204 }) };
}
function failed(status: number, body: unknown = { detail: "English detail" }, headers = {}) {
  return {
    data: undefined,
    error: body,
    response: new Response(JSON.stringify(body), { status, headers }),
  };
}
const coded = (status: number, code: string, headers = {}) =>
  failed(status, { detail: "English detail", error_code: code }, headers);

async function openPage(locale: "ar" | "en" = "en") {
  render(<AccountPage />, { locale });
  await screen.findByRole("heading", { name: locale === "en" ? "Delete my account" : "امسح حسابي" });
}

function fillAndSubmit(value: string, { understood = true } = {}) {
  fireEvent.change(screen.getByLabelText(/Your password|Your account email/), {
    target: { value },
  });
  if (understood) fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.submit(document.querySelector("form")!);
}

describe("P2-6 account page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    window.sessionStorage.setItem(tokenKey, "test-jwt");
    me.mockResolvedValue(ok(user));
  });

  it("sends a visitor without a token to sign-in and asks the API nothing", () => {
    window.sessionStorage.clear();
    render(<AccountPage />, { locale: "en" });
    expect(router.replace).toHaveBeenCalledWith("/auth/sign-in");
    expect(me).not.toHaveBeenCalled();
  });

  it("shows a loading state, then the account details", async () => {
    render(<AccountPage />, { locale: "en" });
    expect(screen.getByRole("status")).toHaveTextContent("Loading your account…");
    expect(await screen.findByText("Mona Adel")).toBeInTheDocument();
    expect(screen.getByText("mona@example.com")).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/");
  });

  it("a 401 while loading clears the token and goes to sign-in", async () => {
    me.mockResolvedValue(failed(401));
    render(<AccountPage />, { locale: "en" });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
    expect(window.sessionStorage.getItem(tokenKey)).toBeNull();
  });

  it("a failed load says so in the locale, and Try again loads again", async () => {
    me.mockResolvedValueOnce(failed(500));
    render(<AccountPage />, { locale: "ar" });
    expect(await screen.findByRole("alert")).toHaveTextContent("ماقدرناش نحمّل بيانات حسابك.");
    fireEvent.click(screen.getByRole("button", { name: "حاول تاني" }));
    expect(await screen.findByText("Mona Adel")).toBeInTheDocument();
    expect(me).toHaveBeenCalledTimes(2);
  });

  it("explains what is deleted and that published skills stay, marked author deleted", async () => {
    await openPage();
    expect(screen.getByText(/Deleted: your projects and skill requests/)).toBeInTheDocument();
    expect(screen.getByText(/stay there, marked "author deleted"/)).toBeInTheDocument();
  });

  it("does not send the delete until the user ticks that it can't be undone", async () => {
    await openPage();
    fillAndSubmit("my password", { understood: false });
    expect(deleteMe).not.toHaveBeenCalled();
    expect(screen.getByRole("checkbox")).toBeRequired();
    expect(screen.getByLabelText("Your password")).toBeRequired();
  });

  it("deletes with the password, clears the token and says the account is gone", async () => {
    deleteMe.mockResolvedValue(deleted());
    await openPage();
    fillAndSubmit("my password");
    const done = await screen.findByRole("heading", { name: "Your account is deleted" });
    expect(deleteMe).toHaveBeenCalledWith({ password: "my password" });
    expect(window.sessionStorage.getItem(tokenKey)).toBeNull();
    expect(done).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent(/marked "author deleted"/);
    expect(screen.getByRole("link", { name: "Back to home" })).toHaveAttribute("href", "/");
  });

  it("a wrong password keeps the account and says the password is wrong", async () => {
    deleteMe.mockResolvedValue(coded(403, "password_incorrect"));
    await openPage();
    fillAndSubmit("wrong password");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "We couldn't delete your account. The password is wrong.",
    );
    expect(screen.getByLabelText("Your password")).toHaveAttribute("aria-invalid", "true");
    expect(window.sessionStorage.getItem(tokenKey)).toBe("test-jwt");
  });

  it("an account without a password switches to the email, which then confirms", async () => {
    deleteMe.mockResolvedValueOnce(coded(403, "confirmation_mismatch"));
    deleteMe.mockResolvedValueOnce(deleted());
    await openPage();
    fillAndSubmit("a guess");
    expect(await screen.findByText(/signs in with GitHub or Google and has no password/)).toBeInTheDocument();
    const email = screen.getByLabelText("Your account email");
    expect(email).toHaveValue("");
    expect(email).toHaveFocus();
    expect(screen.getByRole("radio", { name: "Only with GitHub or Google" })).toBeChecked();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    fireEvent.change(email, { target: { value: "mona@example.com" } });
    fireEvent.submit(document.querySelector("form")!);
    await screen.findByRole("heading", { name: "Your account is deleted" });
    expect(deleteMe).toHaveBeenLastCalledWith({ confirm_email: "mona@example.com" });
  });

  it("the email method sends confirm_email, and a wrong email says so", async () => {
    deleteMe.mockResolvedValue(coded(403, "confirmation_mismatch"));
    await openPage();
    fireEvent.click(screen.getByRole("radio", { name: "Only with GitHub or Google" }));
    fillAndSubmit("other@example.com");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The email you typed isn't this account's email.",
    );
    expect(deleteMe).toHaveBeenCalledWith({ confirm_email: "other@example.com" });
  });

  it("the email method switches back to the password when the account has one", async () => {
    deleteMe.mockResolvedValue(coded(403, "password_incorrect"));
    await openPage();
    fireEvent.click(screen.getByRole("radio", { name: "Only with GitHub or Google" }));
    fillAndSubmit("mona@example.com");
    expect(await screen.findByText("This account has a password. Type the password to confirm.")).toBeInTheDocument();
    expect(screen.getByLabelText("Your password")).toHaveFocus();
  });

  it("too many attempts shows the wait from Retry-After, in Arabic", async () => {
    deleteMe.mockResolvedValue(coded(429, "rate_limited", { "Retry-After": "30" }));
    await openPage("ar");
    fireEvent.change(screen.getByLabelText("كلمة المرور بتاعتك"), { target: { value: "pw" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.submit(document.querySelector("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "ماقدرناش نمسح حسابك. بعت طلبات كتير في وقت قصير. استنى 30 ثانية وبعدين حاول تاني.",
    );
  });

  it.each([
    ["project_busy", "One of your projects still has work running or waiting to run."],
    ["last_admin", "You are the only administrator. Make someone else an administrator first"],
  ])("a 409 %s says what blocks the delete", async (code, text) => {
    deleteMe.mockResolvedValue(coded(409, code));
    await openPage();
    fillAndSubmit("my password");
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(window.sessionStorage.getItem(tokenKey)).toBe("test-jwt");
  });

  it("a 503 from the limiter says the account service is paused", async () => {
    deleteMe.mockResolvedValue(coded(503, "auth_limiter_unavailable"));
    await openPage();
    fillAndSubmit("my password");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The account service is paused for a moment.",
    );
  });

  it("a 401 on delete goes to sign-in", async () => {
    deleteMe.mockResolvedValue(failed(401));
    await openPage();
    fillAndSubmit("my password");
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/auth/sign-in"));
    expect(window.sessionStorage.getItem(tokenKey)).toBeNull();
  });

  it("no answer at all says the service can't be reached", async () => {
    deleteMe.mockRejectedValue(new TypeError("Failed to fetch"));
    await openPage();
    fillAndSubmit("my password");
    expect(await screen.findByRole("alert")).toHaveTextContent("We can't reach the service.");
    expect(screen.getByRole("button", { name: "Delete my account" })).toBeEnabled();
  });
});

describe("P2-6 links to the account page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    me.mockResolvedValue(ok(user));
  });

  it("the home header links to it once signed in", async () => {
    window.sessionStorage.setItem(tokenKey, "test-jwt");
    render(<Home />, { locale: "en" });
    expect(await screen.findByRole("link", { name: "Account settings" })).toHaveAttribute(
      "href",
      "/account",
    );
  });

  it("the home header has no account link when signed out", () => {
    render(<Home />, { locale: "en" });
    expect(screen.queryByRole("link", { name: "Account settings" })).not.toBeInTheDocument();
  });

  it("the My Skills header links to it, in Arabic", async () => {
    window.sessionStorage.setItem(tokenKey, "test-jwt");
    render(<MySkillsPage />, { locale: "ar" });
    expect(await screen.findByRole("link", { name: "إعدادات الحساب" })).toHaveAttribute(
      "href",
      "/account",
    );
  });
});
