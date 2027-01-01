import type { Metadata } from "next";
import { getPublicRegistrySkill } from "@/lib/server-registry";
import SkillDetailPage from "./skill-detail-page";

const fallbackDescription = "تفاصيل المهارات العامة المنشورة على SkillForge.";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ skillId: string }>;
}): Promise<Metadata> {
  const { skillId } = await params;
  const skill = await getPublicRegistrySkill(skillId);

  if (!skill) {
    return {
      title: "المهارة غير متاحة",
      description: fallbackDescription,
      robots: { index: false, follow: false },
    };
  }

  const description = skill.description?.trim() || fallbackDescription;
  return {
    title: skill.name,
    description,
    openGraph: {
      type: "article",
      title: skill.name,
      description,
    },
  };
}

export default async function Page({ params }: { params: Promise<{ skillId: string }> }) {
  const { skillId } = await params;
  return <SkillDetailPage skillId={skillId} />;
}
