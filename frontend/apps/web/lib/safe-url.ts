/**
 * A URL from data someone else wrote (a published spec's sources), made safe to put in an href:
 * only http(s) passes. javascript:, data: and relative URLs return null.
 */
export function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== "string" || !value.trim()) return null;
  try {
    const url = new URL(value.trim());
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}
