import type { Metadata } from "next";
import { getI18n } from "@/lib/i18n/server";
import AdminShell from "./admin-shell";

// P2-1: the admin pages are never indexed, whatever the build's NEXT_PUBLIC_INDEXABLE says.
export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getI18n();
  return { title: t("admin.title"), robots: { index: false, follow: false } };
}

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <AdminShell>{children}</AdminShell>;
}
