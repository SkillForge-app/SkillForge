import type { MetadataRoute } from "next";
import { isIndexable, siteUrl } from "@/lib/site";

// P0-8 (F-11): nothing is crawled unless the build is NEXT_PUBLIC_INDEXABLE=true (staging, previews
// and local builds are not). The sitemap line uses the site's own origin, never a fallback domain.
export default function robots(): MetadataRoute.Robots {
  if (!isIndexable()) {
    return { rules: { userAgent: "*", disallow: "/" } };
  }

  const baseUrl = siteUrl();
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/account", "/admin", "/auth/", "/my/", "/skills/"],
    },
    ...(baseUrl ? { sitemap: `${baseUrl}/sitemap.xml` } : {}),
  };
}
