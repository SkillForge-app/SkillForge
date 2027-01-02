import { getAccessToken } from "./client";
import { ApiRequestError } from "./errors";

/**
 * GET a ZIP with the bearer token and save it in the browser. A failed response throws
 * ApiRequestError (status, parsed body, Retry-After) so the page can classify it.
 * `failure` is the Error message, for logs only: it is never shown to the user.
 */
export async function downloadZip(path: string, fallbackName: string, failure: string) {
  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || window.location.origin;
  const url = new URL(path, baseUrl);
  const token = getAccessToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(url, { method: "GET", headers });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw new ApiRequestError(
      `${failure} (${response.status})`,
      response.status,
      body,
      response.headers.get("Retry-After"),
    );
  }

  const disposition = response.headers.get("content-disposition") ?? "";
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const plainName = disposition.match(/filename="?([^";]+)"?/i)?.[1];
  let fileName = encodedName ? decodeURIComponent(encodedName) : (plainName ?? fallbackName);
  fileName = fileName.replace(/[\\/:*?"<>|\r\n]/g, "-");
  if (!fileName.toLowerCase().endsWith(".zip")) fileName += ".zip";

  const objectUrl = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = fileName;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}
