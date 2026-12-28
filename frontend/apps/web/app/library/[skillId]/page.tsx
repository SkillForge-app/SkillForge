import { notFound } from "next/navigation";
import type { Metadata } from "next";
import SkillDetailPage from "./skill-detail-page";

const previewSkills = [
  {
    id: "code-review",
    title: "Ù…Ø±Ø§Ø¬Ø¹ Ø§Ù„Ø´ÙŠÙØ±Ø©",
    category: "Ø¨Ø±Ù…Ø¬Ø©",
    summary: "Ø±Ø§Ø¬Ø¹ Ø§Ù„ØªØºÙŠÙŠØ±Ø§Øª ÙˆØ§ÙƒØªØ´Ù Ø§Ù„Ù…Ø´ÙƒÙ„Ø§Øª Ø§Ù„Ù…Ø­ØªÙ…Ù„Ø© Ù…Ø¹ ØªÙˆØ¶ÙŠØ­ Ø£Ø«Ø±Ù‡Ø§ ÙˆØ§Ù‚ØªØ±Ø§Ø­ ØªØ­Ø³ÙŠÙ†Ø§Øª.",
    platforms: ["Claude Code", "Codex"],
    version: "1.2.0",
    sources: 4,
    updatedAt: "28 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
  {
    id: "meeting-notes",
    title: "Ù…Ù„Ø®Øµ Ø§Ù„Ø§Ø¬ØªÙ…Ø§Ø¹Ø§Øª",
    category: "Ø¥Ù†ØªØ§Ø¬ÙŠØ©",
    summary: "Ø­ÙˆÙ‘Ù„ Ù…Ù„Ø§Ø­Ø¸Ø§Øª Ø§Ù„Ø§Ø¬ØªÙ…Ø§Ø¹ Ø¥Ù„Ù‰ Ù…Ù„Ø®Øµ ÙˆØ§Ø¶Ø­ ÙˆÙ‚Ø±Ø§Ø±Ø§Øª ÙˆÙ…Ù‡Ø§Ù… Ù…ØªØ§Ø¨Ø¹Ø©.",
    platforms: ["Claude Code"],
    version: "1.0.3",
    sources: 3,
    updatedAt: "25 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
  {
    id: "content-editor",
    title: "Ù…Ø­Ø±Ø± Ø§Ù„Ù…Ø­ØªÙˆÙ‰",
    category: "ÙƒØªØ§Ø¨Ø©",
    summary: "Ø­Ø³Ù‘Ù† Ø§Ù„Ù†ØµÙˆØµ Ù…Ø¹ Ø§Ù„Ø­ÙØ§Ø¸ Ø¹Ù„Ù‰ Ù†Ø¨Ø±Ø© Ø§Ù„ÙƒØ§ØªØ¨ ÙˆØ§Ù„Ø¬Ù…Ù‡ÙˆØ± Ø§Ù„Ù…Ø³ØªÙ‡Ø¯Ù.",
    platforms: ["Codex"],
    version: "2.1.0",
    sources: 5,
    updatedAt: "22 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
  {
    id: "api-documentation",
    title: "Ù…ÙˆØ«Ù‚ ÙˆØ§Ø¬Ù‡Ø§Øª API",
    category: "Ø¨Ø±Ù…Ø¬Ø©",
    summary: "Ø£Ù†Ø´Ø¦ ØªÙˆØ«ÙŠÙ‚Ù‹Ø§ Ø¹Ù…Ù„ÙŠÙ‹Ø§ Ù„Ù†Ù‚Ø§Ø· Ø§Ù„Ù†Ù‡Ø§ÙŠØ© ÙˆØ§Ù„Ø·Ù„Ø¨Ø§Øª ÙˆØ§Ù„Ø§Ø³ØªØ¬Ø§Ø¨Ø§Øª ÙˆØ§Ù„Ø£Ø®Ø·Ø§Ø¡.",
    platforms: ["Claude Code", "Codex"],
    version: "1.1.0",
    sources: 2,
    updatedAt: "19 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
  {
    id: "research-brief",
    title: "Ù…ÙˆØ¬Ø² Ø§Ù„Ø¨Ø­Ø«",
    category: "Ø¨Ø­Ø«",
    summary: "Ù†Ø¸Ù‘Ù… Ø§Ù„Ù…ØµØ§Ø¯Ø± ÙˆØ§Ù„Ù†ØªØ§Ø¦Ø¬ ÙÙŠ Ù…ÙˆØ¬Ø² Ù…Ø®ØªØµØ± ÙŠÙˆØ¶Ø­ Ù…Ø§ Ù†Ø¹Ø±ÙÙ‡ ÙˆÙ…Ø§ ÙŠØ­ØªØ§Ø¬ ØªØ­Ù‚Ù‚Ù‹Ø§.",
    platforms: ["Claude Code"],
    version: "1.0.1",
    sources: 6,
    updatedAt: "15 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
  {
    id: "requirements-helper",
    title: "Ù…Ø³Ø§Ø¹Ø¯ Ø§Ù„Ù…ØªØ·Ù„Ø¨Ø§Øª",
    category: "Ø¥Ù†ØªØ§Ø¬ÙŠØ©",
    summary: "Ø­ÙˆÙ‘Ù„ ÙˆØµÙ Ø§Ù„ÙÙƒØ±Ø© Ø¥Ù„Ù‰ Ù…ØªØ·Ù„Ø¨Ø§Øª ÙˆØ§Ø¶Ø­Ø© ÙˆØ£Ø³Ø¦Ù„Ø© Ù…ÙØªÙˆØ­Ø© ÙˆÙ…Ø¹Ø§ÙŠÙŠØ± Ù‚Ø¨ÙˆÙ„.",
    platforms: ["Codex"],
    version: "1.0.0",
    sources: 3,
    updatedAt: "10 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
  {
    id: "test-case-writer",
    title: "ÙƒØ§ØªØ¨ Ø­Ø§Ù„Ø§Øª Ø§Ù„Ø§Ø®ØªØ¨Ø§Ø±",
    category: "Ø¨Ø±Ù…Ø¬Ø©",
    summary: "Ø§Ø³ØªØ®Ø±Ø¬ Ø³ÙŠÙ†Ø§Ø±ÙŠÙˆÙ‡Ø§Øª Ø§Ù„Ø§Ø®ØªØ¨Ø§Ø± Ù…Ù† Ø§Ù„Ù…ØªØ·Ù„Ø¨Ø§Øª ÙˆØ§Ù„Ø­Ø§Ù„Ø§Øª Ø§Ù„Ø­Ø¯Ù‘ÙŠØ©.",
    platforms: ["Claude Code", "Codex"],
    version: "1.3.0",
    sources: 4,
    updatedAt: "6 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
  {
    id: "weekly-report",
    title: "Ù…Ø¹Ø¯Ù‘ Ø§Ù„ØªÙ‚Ø±ÙŠØ± Ø§Ù„Ø£Ø³Ø¨ÙˆØ¹ÙŠ",
    category: "Ø¥Ù†ØªØ§Ø¬ÙŠØ©",
    summary: "Ø§Ø¬Ù…Ø¹ ØªØ­Ø¯ÙŠØ«Ø§Øª Ø§Ù„Ø£Ø³Ø¨ÙˆØ¹ ÙÙŠ ØªÙ‚Ø±ÙŠØ± Ù…Ù†Ø¸Ù… Ù„Ù„Ø¥Ù†Ø¬Ø§Ø²Ø§Øª ÙˆØ§Ù„Ø¹ÙˆØ§Ø¦Ù‚ ÙˆØ§Ù„Ø®Ø·ÙˆØ§Øª Ø§Ù„ØªØ§Ù„ÙŠØ©.",
    platforms: ["Claude Code"],
    version: "1.0.2",
    sources: 2,
    updatedAt: "1 Ø£ÙƒØªÙˆØ¨Ø± 2026",
  },
];

export function generateStaticParams() {
  return previewSkills.map(({ id }) => ({ skillId: id }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ skillId: string }>;
}): Promise<Metadata> {
  const { skillId } = await params;
  const skill = previewSkills.find((item) => item.id === skillId);

  if (!skill) {
    return { title: "Ù…Ù‡Ø§Ø±Ø© ØºÙŠØ± Ù…ÙˆØ¬ÙˆØ¯Ø©" };
  }

  return {
    title: skill.title,
    description: skill.summary,
    alternates: {
      canonical: `/library/${skill.id}`,
    },
    openGraph: {
      type: "website",
      locale: "ar_EG",
      title: skill.title,
      description: skill.summary,
    },
  };
}

export default async function Page({ params }: { params: Promise<{ skillId: string }> }) {
  const { skillId } = await params;
  const skill = previewSkills.find((item) => item.id === skillId);

  if (!skill) notFound();

  return <SkillDetailPage skill={skill} />;
}

