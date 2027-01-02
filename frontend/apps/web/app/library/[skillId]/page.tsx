import type { Metadata } from "next";
import { getI18n } from "@/lib/i18n/server";
import SkillDetailPage from "./skill-detail-page";

// The root layout's title template adds "| SkillForge".
export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getI18n();
  return { title: t("skillDetail.metaTitle"), description: t("skillDetail.metaDescription") };
}

export default async function Page({ params }: { params: Promise<{ skillId: string }> }) {
  const { skillId } = await params;
  return <SkillDetailPage skillId={skillId} />;
}
