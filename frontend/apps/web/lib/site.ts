/**
 * The site's own origin and whether search engines may index it (P0-8, audit F-11).
 *
 * Both are NEXT_PUBLIC_* variables, so Next.js inlines them at build time: DevOps passes them as
 * build args of the web image (devops/docker/web.Dockerfile). There is no fallback domain: a
 * production build without NEXT_PUBLIC_SITE_URL fails (next.config.ts calls requireSiteUrl), and
 * every build is noindex unless it is built with NEXT_PUBLIC_INDEXABLE=true.
 *
 * The functions read process.env when called, not at import, so tests can set the variables.
 */

/** The site's origin without a trailing slash, or undefined when it is not set (dev, tests). */
export function siteUrl(): string | undefined {
  const value = process.env.NEXT_PUBLIC_SITE_URL?.trim();
  return value ? value.replace(/\/+$/, "") : undefined;
}

/** True only for NEXT_PUBLIC_INDEXABLE=true exactly: staging, previews and local builds are noindex. */
export function isIndexable(): boolean {
  return process.env.NEXT_PUBLIC_INDEXABLE === "true";
}

/** The robots metadata every page inherits from the root layout. */
export function rootRobots(): { index: boolean; follow: boolean } {
  const indexable = isIndexable();
  return { index: indexable, follow: indexable };
}

/**
 * Checks NEXT_PUBLIC_SITE_URL for a production build and returns it as an origin. Throws, which
 * stops `next build`, when it is missing, not an http(s) origin, or has a path, query or hash. An
 * indexable build must also be https.
 */
export function requireSiteUrl(value: string | undefined, indexable: boolean): string {
  const raw = value?.trim();
  if (!raw) {
    throw new Error(
      "NEXT_PUBLIC_SITE_URL is required for a production build: the site's origin, for example " +
        "https://skillforge.example.org (DevOps passes it as a web image build arg).",
    );
  }
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    throw new Error(`NEXT_PUBLIC_SITE_URL is not a URL: ${raw}`);
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    throw new Error(`NEXT_PUBLIC_SITE_URL must be http or https: ${raw}`);
  }
  if (url.pathname !== "/" || url.search || url.hash || url.username || url.password) {
    throw new Error(`NEXT_PUBLIC_SITE_URL must be an origin only (no path, query or hash): ${raw}`);
  }
  if (indexable && url.protocol !== "https:") {
    throw new Error(`NEXT_PUBLIC_INDEXABLE=true needs an https NEXT_PUBLIC_SITE_URL: ${raw}`);
  }
  return url.origin;
}

/** A library skill page's canonical path: /library/<id>, the id percent-encoded once. */
export function skillCanonical(skillId: string): string {
  let id = skillId;
  try {
    id = decodeURIComponent(skillId);
  } catch {
    // Not valid percent-encoding: use it as it is.
  }
  return `/library/${encodeURIComponent(id)}`;
}
