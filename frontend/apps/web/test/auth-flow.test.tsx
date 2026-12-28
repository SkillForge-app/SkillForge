import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
    fireEvent.change(screen.getByLabelText("Ø§Ù„Ø¨Ø±ÙŠØ¯ Ø§Ù„Ø¥Ù„ÙƒØªØ±ÙˆÙ†ÙŠ"), {
      target: { value: user.email },
    });
    fireEvent.change(screen.getByLabelText("ÙƒÙ„Ù…Ø© Ø§Ù„Ù…Ø±ÙˆØ±"), {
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
    fireEvent.change(screen.getByLabelText("Ø§Ù„Ø§Ø³Ù… Ø§Ù„ÙƒØ§Ù…Ù„"), {
      target: { value: user.full_name },
    });
    fireEvent.change(screen.getByLabelText("Ø§Ù„Ø¨Ø±ÙŠØ¯ Ø§Ù„Ø¥Ù„ÙƒØªØ±ÙˆÙ†ÙŠ"), {
      target: { value: user.email },
    });
    fireEvent.change(screen.getByLabelText("ÙƒÙ„Ù…Ø© Ø§Ù„Ù…Ø±ÙˆØ±"), {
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

