import createClient from "openapi-fetch";
import type { paths } from "./schema";

export function createApiClient(baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL ?? "") {
  return createClient<paths>({ baseUrl });
}

export type ApiClient = ReturnType<typeof createApiClient>;
