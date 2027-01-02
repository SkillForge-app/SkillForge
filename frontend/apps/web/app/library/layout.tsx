import type { Metadata } from "next";

// P0-8 (F-11): the library's canonical, here rather than in page.tsx. /library/[skillId] sets its
// own in its layout, so a skill page never inherits this one.
export const metadata: Metadata = {
  alternates: { canonical: "/library" },
};

export default function LibraryLayout({ children }: { children: React.ReactNode }) {
  return children;
}
