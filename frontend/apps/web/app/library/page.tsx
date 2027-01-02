import type { Metadata } from "next";
import { getI18n } from "@/lib/i18n/server";
import LibraryPage from "./library-page";

// The root layout's title template adds "| SkillForge".
export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getI18n();
  return { title: t("library.metaTitle"), description: t("library.metaDescription") };
}

export default function Page() {
  return <LibraryPage />;
}
