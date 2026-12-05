# 10 - 30 سؤال محتمل من اللجنة، وإجابات قصيرة ودقيقة

كل إجابة مبنية على الكود أو الـ docs (المرجع بين قوسين). لو الإجابة فيها نقص، مكتوب بصراحة: **اللجنة بتحترم "ده لسه ناقص وده قراري"** أكتر من إجابة مضبوطة غلط.

## أ) التصميم

**1. إيه دورك في المشروع؟ وإيه حدودك مع AI؟**
أنا Data Engineering: بجمع (crawler) وبعالج (pipeline) وبخزّن (Postgres + pgvector + object storage) وبتتبّع المصدر. AI بتقرر **إيه** يتجمع وإزاي يتقطّع ويتحوّل لـ embedding. أنا مابغيّرش منطقها، بخلّيه configurable (مثال: حجم الـ chunk بيجي من `ExtractConfig` بتاعها، مش رقم عندي). (`CLAUDE.md`)

**2. وريني رحلة صفحة واحدة.**
crawler يجيبها ← `process_document` يطبّع الـ URL، يستخرج (كود AI)، يعمل embed (كود AI)، ثم **ترانزاكشن واحدة** تكتب `documents` و`chunks` و`embeddings` ← الـ views تعرضها لـ AI. (`01-page-journey.md`)

**3. ليه ترانزاكشن واحدة؟**
عشان شرط Backend: chunks النسخة القديمة تتمسح بس بعد ما الجديدة تتخزن، في نفس الترانزاكشن. لو أي حاجة فشلت، كل حاجة بترجع والنسخة القديمة تفضل ظاهرة. (`process.py` مقدمة، اختبار `test_a_database_error_after_the_flip_rolls_everything_back`.)

**4. إيه اللي بيحصل لو الصفحة رجعت لمحتواها القديم (A→B→A)؟**
`record_document_version()` بحالة 3: بتنزّل الحالي وبترجّع **الصف القديم** `is_current`. ما بنعملش insert (الـ unique `(source_id, content_hash)` هيرفضه). chunks القديم كانت اتمسحت فبتتعمل من جديد. (`test_a_b_a_processes_the_returning_version_again`)

**5. ليه `content_hash` وليه `is_current`؟**
`content_hash` (sha256 للـ bytes الخام) بيعرّفنا إن الصفحة اتغيّرت من غير مقارنة نصوص، وبيخلّي إعادة التشغيل idempotent. `is_current` + فهرس unique جزئي بيضمنوا نسخة حالية واحدة لكل source، والـ views بتعرض الحالية بس. (`02-database.md`)

**6. ليه `extract_fingerprint` إجباري؟**
هو هوية إعدادات الاستخراج (sha256 لكل الإعدادات ماعدا `site_boilerplate`). تغيّره = `chunk_config_hash` مختلف = مجموعة chunks جديدة جنب القديمة، فمفيش خلط. بس ده غيّر الـ schema المشترك: chunks أقدم من 4 نوفمبر هتتمسح وBackend لازم يراجع. (`schema-draft.sql:39-50`)

**7. إيه العقد بينك وبين AI؟**
الـ views في `db/knowledge_views.sql`. AI بتقرا `knowledge.knowledge_chunks` بس (READ ONLY). أي تغيير في أسمائها أو أعمدتها محتاج موافقتها. في الـ PR ده اتضافت 4 أعمدة في آخر `chunk_provenance` وزياد وافق. (`06-adapter-and-ai-contract.md`)

**8. إزاي كودك بيكلّم كود AI من غير ما يتأثر لو AI اتغيّرت؟**
عن طريق interfaces صغيرة (`interfaces.py`) وadapter كسول الاستيراد (`adapters/ai.py`)، واختبارات `ai_real` بتثبّت الافتراضات (اتشغلت: 7 passed). بس **الاختبارات دي مش في الـ CI الافتراضي**، فلو AI غيّرت حاجة مش هنعرف تلقائيًا لحد ما الـ job الاختياري يتعمل.

**9. مين بيكتب في الجداول؟**
بس كود `data/`. Backend أكد إنه مش بيكتب في `knowledge.chunks` ولا `knowledge.embeddings`. (`docs/data-architecture.md`)

## ب) الـ Crawler والأمان

**10. إزاي بتضمن إنك ما بتزحفش على URL ممنوع؟**
بنقرا robots.txt قبل أي طلب (cache 24 ساعة)، والـ URL الممنوع **ما بيتطلبش أبدًا** (اختبار `test_a_url_disallowed_by_robots_txt_is_never_requested`). 404/410 = مسموح، 401/403 = نمنع الـ origin كله، أي خطأ = ممنوع 10 دقايق. وكمان denylist يدوية. الـ parser بتاعنا (`robots_rules.py`) حسب RFC 9309: بيفهم `*` و`$`، وأطول قاعدة تكسب، ولو اتساوت Allow تكسب (`test_robots_rfc9309.py`). كنا مستخدمين `urllib.robotparser` وده ما كانش بيعمل كده (`self-review.md` 2)، واتغيّر.

**11. إيه الـ rate limit؟**
ثانية على الأقل بين طلبين لنفس الـ host (`min_interval = 1.0`)، و`Crawl-delay` من robots بيرفعها. المفتاح `host_key` بيعتبر `example.org:443` و`example.org` نفس الـ host. (`crawler/ratelimit.py`)

**12. لو السيرفر قال `Retry-After`؟**
لو الانتظار داخل `max_wait` (60 ثانية) بنستنى ونعيد. لو أكبر، الصفحة بتفشل فورًا (من غير ما نستنى ولا نضغط) وبتتسجل في `pages_failed`، والـ re-crawl schedule بيرجعلها. (اختبار بقيمة 7 ثواني مقابل `max_wait=3`.)

**13. إزاي بتوفّر على السيرفر؟**
ETag و`If-Modified-Since`: لو 304 مابننزّلش الصفحة. **حد:** الـ validators في الذاكرة بس (مش في الداتابيز). كان فيه عيب إنها بتتحدّث قبل ما المعالجة تنجح (`self-review.md` نقطة 4)، **واتصلّح**: صفحة المعالجة فشلت فيها بتتطلب تاني كاملة (`test_validators_are_not_kept_for_a_page_the_pipeline_failed_on`).

**14. هوية الـ crawler؟**
User-Agent معروف: `SkillForgeBot/0.1 (+https://github.com/SkillForge-app/SkillForge; ...)`. مش متخفّي.

**15. إيه اللي بتحميه من الـ prompt injection؟**
فحصه عند AI (`extract_page`)؛ إحنا بنخزّن الحكم (`quality_ok = false` وسبب `injection` و`screening`). الصفحة المرفوضة بتحتفظ بصفها من غير chunks، وchunks النسخة القديمة بتتمسح، فمفيش حاجة منها بتوصل لـ AI. (اختبار `test_a_page_rejected_for_injection_...`)

**16. إيه حد حجم الصفحة؟**
20MB. بنحمّل بـ stream ونوقف لو عدّى الحد، وبنرفض `Content-Length` الأكبر. وصفحة على الحد بالظبط بتتقبل.

## ج) الأداء

**17. أداء البحث؟**
على 100k vector: كل الحالات تحت 100ms حتى p99 (من 2.3ms لـ 70ms). على 500k على جهاز 7.7GB RAM: **الهدف مش متحقق** بـ cache بارد (p50 من 190 لـ 520ms)، وبـ cache دافي p50 = 29.9ms وp95 = 164ms. (`de-02-benchmark.md`)

**18. والمليون chunk (هدف DE-02)؟**
**مقدَّر مش مقاس.** بناء HNSW وقف عند 688k من 1M بعد 94 دقيقة لأن الـ graph خرج من `maintenance_work_mem` (حوالي 482k vector لكل 1GB) فالبناء اتباطأ جدًا. التقدير: أكتر من 5 ساعات، وحجم index حوالي 1.95GB، ومحتاج سيرفر فيه على الأقل 4GB RAM فاضيين للداتابيز. مش هنقول إن الهدف اتحقق.

**19. ليه الأرقام مش دقيقة؟**
الـ vectors عشوائية (أصعب من الحقيقية والـ recall مش مؤشر)، والجهاز صغير فالـ 500k معظمه قراءة ديسك. بنقارن الإعدادات ببعض بس.

**20. إيه أهم اكتشاف في الـ benchmark؟**
(1) من غير `hnsw.iterative_scan` البحث المفلتر بيرجّع **أقل من 10 صفوف** من غير خطأ (5.7 للفلتر الواسع و0.4 للنادر). (2) للـ domain النادر GIN + ترتيب دقيق أحسن من HNSW: 35ms مقابل 274-3242ms عند 500k، ودقة 100%.

## د) التراخيص والخصوصية

**21. إزاي بتتعامل مع التراخيص؟**
سياستين. ملفات SKILL.md اللي ننقل منها: 8 تراخيص مفتوحة بس (MIT وApache-2.0 وBSD وISC وCC0 وUnlicense وCC-BY-4.0)، و**`unknown` مرفوض**. صفحات الويب: label من قايمة AI، والترخيص اللي الصفحة بتصرّح بيه بيكسب. (`licensing.py`)

**22. ممكن تستخدم محتوى بدون ترخيص؟**
كخلفية معرفية بس (استشهد ولا تلصق نص طويل)، **مش كمثال ننقل منه**. مفيش view بيفلتر على الترخيص؛ AI بتطبّق قاعدة الاستشهاد على كل الـ passages.

**23. فيه بيانات شخصية؟**
الجداول بتحتفظ بمحتوى ويب عام فقط. طلبات المستخدمين وحساباتهم عند Backend. حذف بيانات المستخدم (DE-13 للمستخدم) **لسه سؤال مفتوح لـ Backend** (إيه اللي يوصلنا ومدة الحذف المتفق عليها). اللي اتنفّذ من DE-13 هو الـ retention للمحتوى.

**24. إيه الـ retention؟**
raw HTML 30 يوم، نص نضيف لحد ما نسخة جديدة تحل محله، نسخ قديمة 90 يوم، `crawl_runs` 12 شهر. (`storage/retention.py`: الكود جاهز، لكن مفيش scheduler لسه يشغّله يوميًا). ونسخة `is_current` **عمرها ما بتتمسح** (اتصلّح race كان ممكن يمسحها).

**25. إزاي بتتأكد إن كل chunk traceable؟**
`chunk_provenance` view (URL وتاريخ الجلب والترخيص وhash وrun والعنوان وإصدار الـ pipeline والـ config)، و`check_provenance` بيتحقق إن كل chunk ليه الحقول دي وإن `content_hash` فعلًا sha256 النص.

## هـ) الاختبارات والجودة

**26. ليه الاختبارات على داتابيز حقيقية؟**
لأن المنطق المهم جوه Postgres (الدالة والـ CHECK والـ views والـ unique الجزئي). الاختبارات بتعمل داتابيز مؤقتة وترانزاكشن بـ rollback لكل اختبار. النتيجة الحالية: ruff نضيف و**338 passed، 0 skipped**. (`07-testing-and-ci.md`)

**27. إيه "skipped" وليه الـ CI بيفشل عليه؟**
لو الداتابيز مش متاحة الاختبارات بتتعمل skip وتبان خضرا من غير ما تختبر حاجة. فالـ CI بيقرا JUnit وبيفشل لو في أي skip.

## و) الحدود: إيه اللي لسه ناقص؟ (كن صريح)

**28. إيه اللي ما اتعملش؟**
- **Playwright** (صفحات JavaScript): مش مكتوب، فيه interface بس. محتاج OPS-09.
- **client حقيقي لـ GitHub** للـ corpus (DE-08): الـ collector جاهز بـ client وهمي. محتاج شبكة وtoken.
- **حذف بيانات المستخدم** (DE-13) وجداول **DE-10** (datasets) و**DE-12** (analytics): اقتراحات فقط، مستنية موافقة Backend وAI وFE. الـ loader بتاع DE-10 اتكتب.
- **metrics وtraces** (DE-11): فيه logs و7 checks بس، مفيش OpenTelemetry (OPS-10).
- **scheduler وbackup حقيقي** (DE-14): فيه restore drill اتجرّب مرتين (2,000 و20,000 chunk) على داتابيز مؤقتة. مفيش جدولة ولا backup إنتاج (OPS-12).
- **قياس 1M** على سيرفر مناسب.
- **type checker** (mypy) مش موجود.
- مفيش staging ولا GitHub issues للمهام.

**29. إيه أخطر عيب عرفته في شغلك؟**
من `self-review.md`، أربعة لقيناهم في مراجعتنا **واتصلّحوا**: (1) `embeddings.domains` كانت بتفضل قديمة لو نفس الصفحة اتطلبت لـ domain تاني، فالـ cache بيقول "عندي" وAI ما بتلاقيش (اتصلّح في PR A، `test_pipeline.py`). (2) robots wildcards وأطول-match (`robots_rules.py`). (3) robots أكبر من 512KB كان بيتفسّر "مسموح الكل"، دلوقتي "مش متاح" والموقع ما بيتزحفش (`test_robots_rfc9309.py`). (4) الـ corpus كان ممكن يمسح ملفات لو GitHub رجّع "مجهول"، دلوقتي بيسيبها (`test_corpus.py`، بـ client وهمي). الاختبارات من غير مواقع حقيقية ولا GitHub حقيقي.

**30. إيه اللي هتغيّره لو معاك وقت أكتر؟**
أصلّح النقاط الأربعة فوق باختبارات، وأضيف type checker، وأكرر الـ benchmark بـ embeddings حقيقية على سيرفر فيه RAM كفاية، وأحوّل الـ corpus لـ client حقيقي بعد ما DevOps يدّي الـ token.
