import type { Metadata } from "next";
import LegalPage from "@/components/legal-page";

const removalRequestUrl =
  "https://github.com/SkillForge-app/SkillForge/issues/new?template=content-removal.yml";

export const metadata: Metadata = {
  title: "المصادر وطلبات إزالة المحتوى",
  description:
    "كيف يستخدم SkillForge المصادر العامة وكيف يطلب مالك المحتوى مراجعتها أو إزالتها من فهرس المعرفة.",
  alternates: { canonical: "/source-policy" },
};

export default function SourcePolicyPage() {
  return (
    <LegalPage title="المصادر وطلبات إزالة المحتوى" eyebrow="الثقة والإسناد">
      <p>
        قد تستخدم SkillForge صفحات ويب متاحة للعامة في فهرس المعرفة، وتعرض المصادر المستخدمة في
        إنشاء المهارة عندما تكون متاحة.
      </p>

      <h2>السماح بالمصادر والإسناد</h2>
      <p>
        يراعي جمع الصفحات قواعد robots والسياسات المعمول بها. وجود مصدر في الفهرس لا يعني أن كل
        محتواه سيُستخدم في كل مهارة؛ راجع المصادر المعروضة مع المهارة.
      </p>

      <h2>طلب إزالة محتوى</h2>
      <p>
        إذا كنت مالك المحتوى، يمكنك طلب إزالة صفحاتك من فهرس المعرفة، وطلب مراجعة أي مهارة تنقل من
        محتواك. سنرد على الطلب خلال 7 أيام. هذا موعد للرد على الطلب، وليس وعدًا بإتمام الإزالة أو
        المراجعة خلال المدة نفسها.
      </p>
      <p>
        يفتح الرابط نموذجًا في GitHub. طلبات GitHub في هذا المستودع ظاهرة للعامة؛ أرسل روابط الصفحات
        العامة المطلوبة فقط، ولا تضف بريدًا شخصيًا أو معلومات خاصة أو محتوى غير منشور.
      </p>
      <p>
        <a href={removalRequestUrl} target="_blank" rel="noopener noreferrer">
          فتح نموذج Content removal request على GitHub
        </a>
      </p>

      <h2>الدقة والمراجعة</h2>
      <p>
        لا تُعد المصادر سندًا آليًا مطلقًا؛ راجع الاستنتاجات وتحقق منها مقابل المصدر الأصلي، فقد
        تتغير المعلومات بمرور الوقت.
      </p>
    </LegalPage>
  );
}
