import createClient from "openapi-fetch";
import type { paths } from "./schema";

const accessTokenKey = "skillforge_access_token";

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;

  try {
    return window.sessionStorage.getItem(accessTokenKey);
  } catch {
    return null;
  }
}

export function saveAccessToken(token: string) {
  window.sessionStorage.setItem(accessTokenKey, token);
}

export function clearAccessToken() {
  window.sessionStorage.removeItem(accessTokenKey);
}

export function createApiClient(
  baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL ||
    (typeof window === "undefined" ? "" : window.location.origin),
) {
  return createClient<paths>({
    baseUrl,
    fetch: (request: Request) => {
      const headers = new Headers(request.headers);
      const token = getAccessToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);

      return fetch(new Request(request, { headers }));
    },
  });
}

export type ApiClient = ReturnType<typeof createApiClient>;

