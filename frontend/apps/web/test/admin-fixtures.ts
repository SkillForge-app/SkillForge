// P2-1: shared builders for the admin page tests. Responses look like openapi-fetch results.
import { vi } from "vitest";

export const adminId = "aaaaaaaa-0000-4000-8000-000000000001";

export function ok<T>(data: T) {
  return { data, error: undefined, response: { ok: true, status: 200 } };
}

export function failed(status: number, detail: unknown = "English detail", errorCode?: string) {
  const error = errorCode ? { detail, error_code: errorCode } : { detail };
  return { data: undefined, error, response: { ok: false, status } };
}

export function page<T>(items: T[], total = items.length, offset = 0, limit = 20) {
  return ok({ items, total, limit, offset });
}

export const adminUser = {
  id: adminId,
  email: "admin@example.com",
  full_name: "Admin",
  role: "admin",
  is_active: true,
  created_at: "2026-11-01T10:00:00Z",
};

/** Every adminApi() call, as mocks; the check passes unless a test says otherwise. */
export function adminMocks() {
  return {
    check: vi.fn(),
    users: vi.fn(),
    skills: vi.fn(),
    blockedAttempts: vi.fn(),
    takedowns: vi.fn(),
    setRole: vi.fn(),
    takedown: vi.fn(),
  };
}
