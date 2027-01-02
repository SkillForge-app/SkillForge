import type { ApiClient } from "./client";
import type { components } from "./schema";

// P2-1: the admin pages read Backend's P1-8 admin lists (/api/v1/admin/*). Every call is
// admin-only on the Backend; the pages also check /auth/admin/check before they load anything.

export type AdminUser = components["schemas"]["AdminUserItem"];
export type AdminUserPage = components["schemas"]["AdminUserPage"];
export type AdminSkill = components["schemas"]["AdminSkillItem"];
export type AdminSkillPage = components["schemas"]["AdminSkillPage"];
export type AdminBlockedAttempt = components["schemas"]["AdminBlockedAttemptItem"];
export type AdminBlockedAttemptPage = components["schemas"]["AdminBlockedAttemptPage"];
export type AdminTakedown = components["schemas"]["AdminTakedownItem"];
export type AdminTakedownPage = components["schemas"]["AdminTakedownPage"];
export type AdminRole = components["schemas"]["AdminRoleUpdate"]["role"];
export type AdminSkillFilter = "published" | "taken_down" | "all";
export type PageQuery = { limit: number; offset: number };

export const adminApi = (client: ApiClient) => ({
  check: (signal?: AbortSignal) => client.GET("/api/v1/auth/admin/check", { signal }),

  users: (query: PageQuery, signal?: AbortSignal) =>
    client.GET("/api/v1/admin/users", { params: { query }, signal }),

  skills: (query: PageQuery & { status: AdminSkillFilter }, signal?: AbortSignal) =>
    client.GET("/api/v1/admin/skills", { params: { query }, signal }),

  blockedAttempts: (query: PageQuery, signal?: AbortSignal) =>
    client.GET("/api/v1/admin/blocked-attempts", { params: { query }, signal }),

  takedowns: (query: PageQuery, signal?: AbortSignal) =>
    client.GET("/api/v1/admin/takedowns", { params: { query }, signal }),

  setRole: (userId: string, role: AdminRole) =>
    client.POST("/api/v1/admin/users/{user_id}/role", {
      params: { path: { user_id: userId } },
      body: { role },
    }),

  /** The existing BE-14 takedown: makes the skill private and blocks its packages. */
  takedown: (skillId: string, reason: string) =>
    client.POST("/api/v1/registry/skills/{skill_id}/takedown", {
      params: { path: { skill_id: skillId } },
      body: { reason },
    }),
});

export type AdminApi = ReturnType<typeof adminApi>;

/** The two 409 details of POST /admin/users/{id}/role (backend/app/services/admin.py). */
export const ownRoleDetail = "You cannot change your own role";
export const lastAdminDetail = "At least one active administrator is required";
