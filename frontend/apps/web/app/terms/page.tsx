import type { Metadata } from "next";
import LegalPage from "@/components/legal-page";

export const metadata: Metadata = {
  title: "شروط الاستخدام",
  description: "شروط استخدام منصة SkillForge.",
  alternates: { canonical: "/terms" },
};

export default function TermsPage() {
  return (
    <LegalPage title="شروط الاستخدام" eyebrow="شروط المنصة">
      <p>
        باستخدامك SkillForge، توافق على استخدام المنصة بشكل مشروع والمسؤولية عن المحتوى الذي تنشئه
        أو ترفعه.
      </p>
      <h2>الاستخدام المقبول</h2>
      <p>
        لا يجوز إساءة استخدام الخدمة أو محاولة الوصول غير المصرح به أو استخدام ناتجها لانتهاك حقوق
        الآخرين.
      </p>
      <h2>المحتوى والملكية</h2>
      <p>
        تظل ملكية المستخدم لمادته محفوظة وفق العقد الذي يُحدد لاحقًا، مع منح المنصة الحقوق التشغيلية
        اللازمة لتقديم الخدمة.
      </p>
    </LegalPage>
  );
}
