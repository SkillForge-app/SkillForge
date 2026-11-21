# 00 - الصورة الكبيرة

الملفات دي مكتوبة لمهندس لسه بيتعلم Git وDocker وPostgres وهيعرض المشروع قدام لجنة. كل رقم أو سلوك فيها مأخوذ من الكود أو الـ docs أو من نتيجة اتشغلت فعلًا. أي حاجة مش متأكد منها مكتوب جنبها **"غير متأكد"**.

## المشروع في جملة

SkillForge موقع + AI pipeline بيولّد "skills" قابلة للتسطيب (ملف `SKILL.md` + فولدر `references/`) لـ Claude Code وCodex. (المصدر: `data/CLAUDE.md`، قسم Project.)

الـ pipeline بتاع AI: Request Analyzer ← Gap Checker ← Knowledge Collector ← Skill Architect ← SkillSpec ← compilers ← Evaluation ← Optimizer.

## دور الـ Data Engineering (DE) - أنا

أنا مسؤول عن الأنظمة اللي بتجمع البيانات وتعالجها وتخزنها: الـ crawler، الـ pipeline، schema قاعدة المعرفة، فهارس pgvector، تخزين الملفات (object storage)، الـ provenance (المصدر)، corpus الـ skills العامة، datasets التقييم، الـ analytics، وخصوصية البيانات.

**القاعدة الذهبية** (من `data/CLAUDE.md`): AI بتقرر **إيه** اللي يتجمع وإزاي يتفسّر (المصادر، التقطيع، الـ embeddings، جودة الـ retrieval). أنا بابني وأشغّل الأنظمة اللي بتعمل ده على نطاق كبير. **مابغيّرش منطق AI، بخليه قابل للضبط (configurable).**

مثال حقيقي من الكود: حجم الـ chunk مش رقم مكتوب عندي. بيجي من `ExtractConfig` بتاع AI (الـ default: 180 كلمة حجم و40 كلمة overlap). شوف `data/skillforge_data/pipeline/config.py`، الدالة `PipelineConfig.chunk_config()`.

## الفرق التانية وإيه العلاقة معاها

| الفريق | بيدّيني / بياخد مني | الحاجة المشتركة |
|---|---|---|
| **AI** | كودهم `extract_page` و`embed_sync` و`normalise_url` و`ExtractConfig` (في `ai/core`). بياخدوا مني الـ view `knowledge.knowledge_chunks` | الـ views عقد بينا: `data/db/knowledge_views.sql`. أي تغيير فيه محتاج موافقة AI |
| **Backend** | بيشاركني نفس الداتابيز. هم أكدوا إنهم **مش بيكتبوا** في `knowledge.chunks` ولا `knowledge.embeddings` | الـ schema: `data/db/schema-draft.sql`. أي تغيير فيه بـ PR يوافق عليه Backend |
| **DevOps** | `compose.yaml` (Postgres + pgvector + Redis)، الـ CI، التخزين، وتحميل موديل الـ embedding مسبقًا في staging والإنتاج | ترتيب تحميل ملفات SQL، و`SKILLFORGE_MODEL_CACHE` |
| **Frontend** | هيستهلك أحداث الـ analytics (اقتراح DE-12، لسه مش متطبّق) | عقد الأحداث |

كل ده من `data/CLAUDE.md` (قسم Contracts) و`data/docs/data-architecture.md` (قسم "Who writes, who reads").

## رسم نصي: رحلة صفحة لحد `knowledge_chunks`

```
   الإنترنت
      |
      v
 [1] Crawler (crawler/fetcher.py)
      - robots.txt؟  - rate limit؟  - retries؟  - ETag؟
      |  bytes الصفحة
      v
 [2] Pipeline (pipeline/process.py : process_document)
      - normalise_url (كود AI)
      - رفع الـ raw HTML لـ object storage
      - extract_page (كود AI): نص نضيف + chunks + جودة + حكم "injection"
      - embed_sync (كود AI): vector 384 رقم لكل chunk
      |
      v   ترانزاكشن واحدة (BEGIN ... COMMIT)
 [3] Postgres (schema knowledge)
      sources -> documents -> chunks -> embeddings
      active_config (أي نسخة تظهر)
      |
      v   views (db/knowledge_views.sql)
 [4] knowledge.chunk_provenance   (أي chunk: المصدر والتاريخ والترخيص)
     knowledge.retrievable_chunks (للـ retrieval API)
     knowledge.knowledge_chunks   <-- AI بتقرا من هنا بس
```

**ملاحظة مهمة:** الـ crawler (الخطوة 1) والـ pipeline (الخطوة 2) كودين منفصلين. الـ `Crawler.run` بيجيب الصفحة ويسلّمها لدالة `on_page` اللي هي عادة `process_document`. (`crawler/run.py`)

## الخريطة: إيه الملف اللي بيقولك عن إيه

| عايز تفهم | اقرا |
|---|---|
| رحلة صفحة | `01-page-journey.md` |
| الجداول والـ views | `02-database.md` |
| الـ crawler | `03-crawler.md` |
| الـ pipeline والترانزاكشن | `04-pipeline.md` |
| التخزين والتكرار والـ cache والتراخيص | `05-storage-dedup-cache-licensing.md` |
| الكلام مع AI | `06-adapter-and-ai-contract.md` |
| الاختبارات والـ CI | `07-testing-and-ci.md` |
| الأرقام والأداء | `08-benchmark.md` |
| القرارات | `09-decisions-and-tradeoffs.md` |
| أسئلة اللجنة | `10-viva-questions.md` |
| المصطلحات | `11-glossary.md` |

## حالة الشغل بصراحة (21 نوفمبر 2026)

- الـ PR #32 (من `Data-Engineering` لـ `main`) مفتوح والـ CI أخضر، مستني موافقة AI وData Engineering. (`data/docs/p5-plan.md`، قسم Status.)
- آخر نتيجة اختبارات: `ruff` نضيف، و`pytest -q -rs` = **338 passed، 0 skipped، 7 deselected**. الـ 7 دول هما اختبارات `ai_real`. اتشغلوا مرة وحدة في بيئة منفصلة: **7 passed**. (`data/docs/p6-progress.md`.)
- لسه ناقص: Playwright، client حقيقي لـ GitHub، user data deletion (DE-13 للمستخدم)، metrics وtraces، scheduler، backup حقيقي. التفاصيل في `10-viva-questions.md`.
