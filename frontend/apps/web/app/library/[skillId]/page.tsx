import type { Metadata } from "next";
import { getI18n } from "@/lib/i18n/server";
import { getPublicRegistrySkill } from "@/lib/server-registry";
import SkillDetailPage from "./skill-detail-page";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ skillId: string }>;
}): Promise<Metadata> {
  const [{ skillId }, { t }] = await Promise.all([params, getI18n()]);
  const skill = await getPublicRegistrySkill(skillId);
  const fallbackTitle = t("skillDetail.notFoundTitle");
  const fallbackDescription = t("skillDetail.metaDescription");

  if (!skill) {
    return {
      title: fallbackTitle,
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
