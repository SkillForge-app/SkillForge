# 12 - الحالة الصادقة للعرض (21 نوفمبر 2026)

**المصدر:** شروط الإنجاز ("Done when") من `data/CLAUDE.md` و`p5-plan.md` (اللي اتكتب من نص خطة الـ PDF اللي اتلصق). **ما قدرتش أفتح `de-task-plan.pdf` نفسه** (مفيش أداة PDF)، فأي فرق بين النص والـ PDF **غير متأكد منه**. النتائج الأخيرة: `ruff` نضيف، `pytest` **338 passed، 0 skipped، 7 deselected**، و`ai_real` **7 passed** (مرة واحدة). PR #32 مفتوح والـ CI أخضر ومستني موافقة AI وData Engineering.

| المهمة | الحالة | الشرط ("Done when") وإيه المتحقق فيه | مستنية مين / الناقص |
|---|---|---|---|
| **DE-01** schemas + retention | **تقريبًا كاملة** | "reviewed by BE and AI": اتراجعت في PR #17/#18 والـ views وافقت عليها AI. تغيير الـ CHECK بتاع `chunk_config` (5 مفاتيح) في PR #32 **مستني Backend** | Backend. مفيش migrations (الـ schema `draft`) |
| **DE-02** pgvector + HNSW | **جزئية** | "< 100ms على 1M": **مقاس** عند 100k (كله تحت 100ms) و500k (**مش متحقق** بـ cache بارد، p50 190-520ms). **المليون مقدَّر مش مقاس** (البناء وقف عند 688k بعد 94 دقيقة) | سيرفر فيه RAM كفاية (4GB+ فاضي) |
| **DE-03** object storage | **جزئية** | الـ layout متوثّق ومتكتب (S3 adapter + memory + jobs يومية). ما اتجرّبش على MinIO/S3 حقيقي | DevOps (MinIO/prod storage) |
| **DE-04** crawler | **كاملة ما عدا Playwright** | "ممنوع URL ما يتطلبش (متختبر)": متحقق. عيوب `self-review.md` 2 و3 و4 (wildcards وأطول-match، وrobots أكبر من 512KB، والـ validators) **اتصلّحت ولها اختبارات** (`test_robots_rfc9309.py` و`test_crawler.py`). وأسماء الـ denylist بقت بتتمنع سواء مكتوبة بحروف كبيرة أو صغيرة (`test_fetch_causes.py`) | Playwright محتاج OPS-09 |
| **DE-05** pipeline | **كاملة** | "إعادة التشغيل بنفس الناتج": متختبر. الـ adapter الحقيقي اتجرّب (7 passed، مرة واحدة). **الـ CI الافتراضي ما بيشغّلش `ai_real`** | job اختياري من DevOps. عيب `embeddings.domains` القديمة (`self-review.md` 1) **اتصلّح في PR A** (مفيش job بيصلّح الصفوف القديمة لوحدها) |
| **DE-06** provenance | **كاملة** | "كل chunk traceable": view `chunk_provenance` (14 عمود) و`check_provenance` | - |
| **DE-07** dedup | **كاملة** | "duplicate rate per crawl": `duplicate_rate` متكتوب ومتختبر. كشف اللغة وفلاتر الجودة عند AI (قراءتي للمهمة، **التأكيد لسه**) | تأكيد AI |
| **DE-08** corpus + تراخيص | **جزئية** | "تراخيص مفتوحة بس": السياسة كاملة (8 تراخيص، `unknown` مرفوض). الـ collector شغّال بـ **client وهمي** (18 اختبار) | client GitHub حقيقي (شبكة + token + OPS-09). عيب سحب الملفات لما GitHub يرجّع "مجهول" (`self-review.md` 5) **اتصلّح**: الملف بيفضل (`test_corpus.py`)، بـ client وهمي بس |
| **DE-09** cache | **كاملة كدوال** | "الطلب التاني في نفس الـ domain يعيد استخدام الـ cache": متختبر. حدود الحداثة (30/90 يوم، 5 مستندات) **افتراضات** | جدولة (DE-14)، وسجل boilerplate لكل host (اقتراح) |
| **DE-10** datasets | **جزئية** | "كل run بتسجّل dataset version": الـ loader بيتحقق من `dataset_sha256` بنفس طريقة AI (17 اختبار، على ملفات AI الحقيقية). الجداول **اقتراح فقط** | AI (مين بيشغّل الـ runs؟) وBackend (schema جديد) |
| **DE-11** monitoring | **جزئية** | "تنبيه على run فاشل أو فاضي": 7 checks (منها `failed_run` و`empty_run`) و`Notifier` وlog notifier. **مفيش metrics ولا traces**. check اتساق `embeddings.domains` اللي الـ docs وعدت بيه **مش مكتوب** | OPS-10 |
| **DE-12** analytics | **اقتراح فقط** | "dashboard مستخدمة في المراجعة الأسبوعية": مفيش جدول ولا dashboard. اقتراح v2 (أحداث بأنواع الحقول) واتجرّب SQL على داتابيز مؤقتة | **Frontend وBackend** لازم يوافقوا (ده contract) وBE-18 |
| **DE-13** privacy | **جزئية** | "مسح بيانات المستخدم في المدة المتفق عليها": **مش متحقق**. الـ retention للمحتوى متنفّذ (نسخ قديمة 90 يوم، `crawl_runs` 12 شهر) | Backend: إيه بيانات المستخدم اللي توصلنا؟ والمدة (افتراض تخطيط 30 يوم **مش متفق عليها**). BE-04 |
| **DE-14** prod pipelines + backup | **جزئية** | "restore drill passed": الـ drill اتجرّب **مرتين** (2,000 و20,000 chunk) على داتابيز مؤقتة: **PASSED** (backup 2.7 و11.0 ثانية، restore 2.9 و22.0 ثانية، والـ restore بيشمل إعادة بناء HNSW). مفيش scheduler ولا backup إنتاج، ولا restore بحجم الإنتاج | DevOps (OPS-12) |
| **DE-15** capacity plan | **كاملة كوثيقة** | "reviewed with DevOps": الوثيقة مكتوبة بصيغ من أرقام مقاسة (3.3KB للـ chunk في الجداول، 1.95KB للـ vector في HNSW) وثلاث سيناريوهات (5k/50k/500k صفحة). **المراجعة مع DevOps لسه** | DevOps + مدخلات من AI |
| **DE-16** optimizer data + MLflow | **ما بدأتش** | "كل optimizer run reproducible" | AI-23 وMLflow من DevOps |

## ما اتقاس وما اتقدّر

- **مقاس:** أزمنة الاستعلام عند 100k و500k (vectors عشوائية، جهاز 7.7GB)، حجم HNSW (195MB و977MB)، حجم الجداول عند 1M (3.3GB)، زمن الـ restore drill، نتايج الاختبارات (338 passed و`ai_real` 7 passed).
- **مقدَّر (مش مقاس):** كل حاجة عند **1M** (حجم HNSW 1.95GB، بناء أكتر من 5 ساعات، زمن الاستعلام 45-90ms)، سيناريوهات الـ capacity، حدود الـ cache (30/90 يوم)، عتبات الـ monitoring، ومدة الحذف 30 يوم.
- **تحذير:** الـ benchmark بـ vectors عشوائية؛ الـ recall فيه مش مؤشر على الإنتاج.

## لو سألوا: "إيه اللي ما اتعملش؟"

نقول بالترتيب وبهدوء:

1. **ثلاث مهام مستنية قرار قسم تاني، مش تقصير:** DE-10 وDE-12 (contracts محتاجين AI وBackend وFrontend) وDE-13 للمستخدم (محتاجين Backend).
2. **اللي محتاج DevOps:** Playwright وclient GitHub الحقيقي وmetrics/traces وscheduler وbackup والـ staging (OPS-09 وOPS-10 وOPS-12 وOPS-06).
3. **اللي ما قدرناش نثبته:** المليون chunk (مقدَّر مش مقاس)، وأداء 500k على جهاز صغير بـ cache بارد (الهدف مش متحقق هناك).
4. **اللي لقيناه في مراجعتنا لنفسنا وصلّحناه:** أربع عيوب سلوكية كانت مكتوبة في `self-review.md` (الـ domains القديمة وrobots wildcards وrobots الكبير وسحب الـ corpus). **الأربعة اتصلّحوا ولهم اختبارات** (عيب الـ domains في PR A). الاختبارات على داتابيز مؤقتة وبدائل وهمية، مش على مواقع حقيقية ولا GitHub حقيقي. و`self-review.md` فيها نقط تانية غير دول، ومنها اللي لسه مفتوح.
5. **نقص في العملية:** مفيش type checker، ومفيش GitHub issues للمهام، و`ai_real` مش في الـ CI الافتراضي.
