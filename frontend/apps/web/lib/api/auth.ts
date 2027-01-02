import type { ApiClient } from "./client";
import type { components } from "./schema";

export type LoginInput = components["schemas"]["UserLoginRequest"];
export type RegisterInput = components["schemas"]["UserRegisterRequest"];
export type AuthResponse = components["schemas"]["AuthResponse"];
export type CurrentUser = components["schemas"]["UserResponse"];
/** P2-6: `password`, or `confirm_email` for an account that signs in only with GitHub or Google. */
export type AccountDeleteInput = components["schemas"]["AccountDeleteRequest"];

export const authApi = (client: ApiClient) => ({
  login: (body: LoginInput) => client.POST("/api/v1/auth/login", { body }),
  register: (body: RegisterInput) => client.POST("/api/v1/auth/register", { body }),
  me: (signal?: AbortSignal) => client.GET("/api/v1/auth/me", { signal }),
  deleteMe: (body: AccountDeleteInput) => client.DELETE("/api/v1/auth/me", { body }),
});
