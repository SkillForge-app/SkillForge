import { fireEvent, render, screen, waitFor } from "./render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { replace, refresh } = vi.hoisted(() => ({ replace: vi.fn(), refresh: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, refresh }),
}));

import AuthForm from "@/app/auth/auth-form";
import { createApiClient } from "@/lib/api/client";
import { projectsApi } from "@/lib/api/projects";

const user = {
  id: "9fb8fe13-f21b-423f-a5f0-83cb884a17a0",
  email: "omar@example.com",
  full_name: "Omar Khairy",
  role: "user",
  is_active: true,
  created_at: "2026-12-27T10:00:00Z",
};

function asRequest(input: RequestInfo | URL) {
  return input instanceof Request ? input : new Request(input);
}

const fetchMock = vi.fn<typeof fetch>(async (request) => {
  const path = new URL(asRequest(request).url).pathname;
  if (path.endsWith("/auth/login") || path.endsWith("/auth/register")) {
    return Response.json({
      user,
      token: { access_token: "test-jwt", token_type: "bearer", expires_in: 3600 },
    }, { status: path.endsWith("/auth/register") ? 201 : 200 });
  }
  return Response.json([]);
});

describe("FE-07 authentication", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    replace.mockReset();
    refresh.mockReset();
    fetchMock.mockClear();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => vi.unstubAllGlobals());

  it("logs in, stores the bearer token, and sends it with later API calls", async () => {
    render(<AuthForm mode="sign-in" />);
    fireEvent.change(screen.getByLabelText("البريد الإلكتروني"), {
      target: { value: user.email },
    });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), {
      target: { value: "correct horse battery staple" },
    });
    fireEvent.submit(document.querySelector("form")!);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    expect(window.sessionStorage.getItem("skillforge_access_token")).toBe("test-jwt");
    await waitFor(() => expect(window.sessionStorage.getItem("skillforge_access_token")).toBe("test-jwt"));

    await projectsApi(createApiClient()).list();
    const request = fetchMock.mock.calls[1]?.[0];
    expect(request).toBeDefined();
    const typedRequest = asRequest(request!);
    expect(typedRequest.headers.get("authorization")).toBe("Bearer test-jwt");
  });

  it("registers with the required full name and minimum password length", async () => {
    render(<AuthForm mode="sign-up" />);
    fireEvent.change(screen.getByLabelText("الاسم الكامل"), {
      target: { value: user.full_name },
    });
    fireEvent.change(screen.getByLabelText("البريد الإلكتروني"), {
      target: { value: user.email },
    });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), {
      target: { value: "correct horse battery staple" },
    });
    fireEvent.submit(document.querySelector("form")!);

    await waitFor(() => expect(window.sessionStorage.getItem("skillforge_access_token")).toBe("test-jwt"));
    const request = fetchMock.mock.calls[0]?.[0];
    expect(request).toBeDefined();
    const typedRequest = asRequest(request!);
    expect(new URL(typedRequest.url).pathname).toBe("/api/v1/auth/register");
    expect(await typedRequest.clone().json()).toMatchObject({
      email: user.email,
      full_name: user.full_name,
      password: "correct horse battery staple",
    });
  });
});


describe("P1-1 sign-in and sign-up limits", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    replace.mockReset();
  });

  afterEach(() => vi.unstubAllGlobals());

  function answer(status: number, code: string, headers: Record<string, string> = {}) {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () =>
        Response.json({ detail: "English detail", error_code: code }, { status, headers }),
      ),
    );
  }

  function submit(mode: "sign-in" | "sign-up", locale: "ar" | "en") {
    render(<AuthForm mode={mode} />, { locale });
    const label = (ar: string, en: string) => screen.getByLabelText(locale === "ar" ? ar : en);
    if (mode === "sign-up") {
      fireEvent.change(label("الاسم الكامل", "Full name"), { target: { value: user.full_name } });
    }
    fireEvent.change(label("البريد الإلكتروني", "Email"), { target: { value: user.email } });
    fireEvent.change(label("كلمة المرور", "Password"), {
      target: { value: "correct horse battery staple" },
    });
    fireEvent.submit(document.querySelector("form")!);
  }

  it("a 429 on sign-in says how long to wait, in English", async () => {
    answer(429, "rate_limited", { "Retry-After": "120" });
    submit("sign-in", "en");
    expect(await screen.findByText(/We couldn't sign you in\./)).toHaveTextContent(
      "We couldn't sign you in. You sent a lot of requests in a short time. Wait 2 minutes, then try again.",
    );
    expect(window.sessionStorage.getItem("skillforge_access_token")).toBeNull();
    expect(replace).not.toHaveBeenCalled();
  });

  it("a 429 on sign-in says how long to wait, in Arabic", async () => {
    answer(429, "rate_limited", { "Retry-After": "30" });
    submit("sign-in", "ar");
    expect(await screen.findByText(/ماقدرناش نسجّل دخولك\./)).toHaveTextContent(
      "ماقدرناش نسجّل دخولك. بعت طلبات كتير في وقت قصير. استنى 30 ثانية وبعدين حاول تاني.",
    );
  });

  it("a 429 on sign-up without Retry-After still asks to wait", async () => {
    answer(429, "rate_limited");
    submit("sign-up", "en");
    expect(await screen.findByText(/We couldn't create your account\./)).toHaveTextContent(
      "Wait a little, then try again.",
    );
  });

  it("a 503 from the limiter says the account service is paused, in both languages", async () => {
    answer(503, "auth_limiter_unavailable");
    submit("sign-in", "en");
    expect(await screen.findByText(/We couldn't sign you in\./)).toHaveTextContent(
      "The account service is paused for a moment. Try again in a little while.",
    );
  });

  it("a 503 from the limiter in Arabic", async () => {
    answer(503, "auth_limiter_unavailable");
    submit("sign-in", "ar");
    expect(await screen.findByText(/ماقدرناش نسجّل دخولك\./)).toHaveTextContent(
      "خدمة الحسابات متوقفة مؤقتًا. حاول تاني بعد شوية.",
    );
  });

  it("a wrong password still shows the wrong-credentials text", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () =>
        Response.json({ detail: "Invalid email or password" }, { status: 401 }),
      ),
    );
    submit("sign-in", "en");
    expect(await screen.findByText("The email or the password is wrong.")).toBeInTheDocument();
  });
});
