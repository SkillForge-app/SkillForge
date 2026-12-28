import type { Metadata } from "next";
import SkillDetailPage from "./skill-detail-page";

export const metadata: Metadata = {
  title: "ØªÙØ§ØµÙŠÙ„ Ø§Ù„Ù…Ù‡Ø§Ø±Ø© | SkillForge",
  description: "ØªÙØ§ØµÙŠÙ„ Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª Ø§Ù„Ù…Ù†Ø´ÙˆØ±Ø© Ø¹Ù„Ù‰ SkillForge.",
};

export default async function Page({ params }: { params: Promise<{ skillId: string }> }) {
  const { skillId } = await params;
  return <SkillDetailPage skillId={skillId} />;
}
