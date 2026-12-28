import type { ApiClient } from "./client";
import type { components } from "./schema";

export type LoginInput = components["schemas"]["UserLoginRequest"];
export type RegisterInput = components["schemas"]["UserRegisterRequest"];
export type AuthResponse = components["schemas"]["AuthResponse"];

export const authApi = (client: ApiClient) => ({
  login: (body: LoginInput) => client.POST("/api/v1/auth/login", { body }),
  register: (body: RegisterInput) => client.POST("/api/v1/auth/register", { body }),
  me: (signal?: AbortSignal) => client.GET("/api/v1/auth/me", { signal }),
});

