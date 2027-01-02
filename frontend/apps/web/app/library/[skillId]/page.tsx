import type { Metadata } from "next";
import SkillDetailPage from "./skill-detail-page";

export const metadata: Metadata = {
  title: "تفاصيل المهارة | SkillForge",
  description: "تفاصيل المهارات المنشورة على SkillForge.",
};

export default async function Page({ params }: { params: Promise<{ skillId: string }> }) {
  const { skillId } = await params;
  return <SkillDetailPage skillId={skillId} />;
}
