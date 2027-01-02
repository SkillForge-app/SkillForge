import type { Metadata } from "next";
import { skillCanonical } from "@/lib/site";

// P0-8 (F-11): each skill page's canonical is its own URL. Set here, not in page.tsx, so the page's
// own metadata (title, description) can change without losing it.
export async function generateMetadata({
  params,
}: {
  params: Promise<{ skillId: string }>;
}): Promise<Metadata> {
  const { skillId } = await params;
  return { alternates: { canonical: skillCanonical(skillId) } };
}

export default function SkillLayout({ children }: { children: React.ReactNode }) {
  return children;
}
